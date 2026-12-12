#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# Host test of tools/selinux/denials.sh: runs it on two made-up logs under every shell found (sh, and ksh,
# dash, mksh when present) and compares the output with what is expected below. Needs no phone.
#
#   sh tools/selinux/hosttest/run.sh
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
T=$(mktemp -d) || exit 1
trap 'rm -rf "$T"' EXIT

# A kernel log: a denial logged twice, a property denial of init, a line that is no denial, a "granted" line.
cat > "$T/dmesg" <<'END'
<5>[   12.340000] type=1400 audit(1700000000.123:5): avc:  denied  { read write } for  pid=1 comm="init" name="ttyGS0" dev="tmpfs" ino=4242 scontext=u:r:init:s0 tcontext=u:object_r:gadget_serial_device:s0 tclass=chr_file permissive=1
<5>[   12.350000] type=1400 audit(1700000000.124:6): avc:  denied  { read write } for  pid=1 comm="init" name="ttyGS0" dev="tmpfs" ino=4242 scontext=u:r:init:s0 tcontext=u:object_r:gadget_serial_device:s0 tclass=chr_file permissive=1
<6>[   13.000000] init: starting service 'example'...
<5>[   14.000000] init: avc:  denied  { set } for property=example.unlabelled pid=77 uid=0 gid=0 scontext=u:r:vendor_init:s0 tcontext=u:object_r:default_prop:s0 tclass=property_service permissive=1
<5>[   15.000000] type=1400 audit(1700000001.000:9): avc:  granted  { execute } for  pid=5 comm="sh" scontext=u:r:shell:s0 tcontext=u:object_r:shell_exec:s0 tclass=file
END

# A logcat: one denial twice and once with another permission, one without a file, a line that is no denial.
cat > "$T/logcat" <<'END'
01-01 00:00:20.000   301   301 W health@2.1-serv: type=1400 audit(0.0:21): avc: denied { read } for name="present" dev="sysfs" ino=900 scontext=u:r:hal_health_default:s0 tcontext=u:object_r:sysfs:s0 tclass=file permissive=1
01-01 00:00:21.000   301   301 W health@2.1-serv: type=1400 audit(0.0:22): avc: denied { read } for name="present" dev="sysfs" ino=900 scontext=u:r:hal_health_default:s0 tcontext=u:object_r:sysfs:s0 tclass=file permissive=1
01-01 00:00:22.000   301   301 W health@2.1-serv: type=1400 audit(0.0:23): avc: denied { getattr } for path="/sys/devices/platform/example/power_supply/battery/present" dev="sysfs" ino=900 scontext=u:r:hal_health_default:s0 tcontext=u:object_r:sysfs:s0 tclass=file permissive=1
01-01 00:00:30.000  2000  2000 W RenderThread: type=1400 audit(0.0:30): avc: denied { getopt } for scontext=u:r:platform_app:s0:c512,c768 tcontext=u:r:zygote:s0 tclass=unix_stream_socket permissive=1
01-01 00:00:31.000  2000  2000 I example : a line that is not a denial
END

cat > "$T/want" <<'END'
== denials, kernel log
      2 init gadget_serial_device chr_file read write 
      1 vendor_init default_prop property_service set 
== denials, logcat
      2 hal_health_default sysfs file read 
      1 platform_app zygote unix_stream_socket getopt 
      1 hal_health_default sysfs file getattr 
== detail, kernel log
      2 init gadget_serial_device chr_file {read write } comm="init" name="ttyGS0"
      1 vendor_init default_prop property_service {set } property=example.unlabelled
== detail, logcat
      2 hal_health_default sysfs file {read } name="present"
      1 hal_health_default sysfs file {getattr } path="/sys/devices/platform/example/power_supply/battery/present"
== counts
kernel log: 3
logcat: 4
== end
END

# uniq -c pads its count differently from one system to the next
counts() { sed -e 's/^ *\([0-9][0-9]*\) /\1 /' "$@"; }
rc=0
ran=0
for shell in sh ksh dash mksh; do
	command -v "$shell" >/dev/null 2>&1 || continue
	ran=$((ran + 1))
	Q20_DENIALS_DMESG="$T/dmesg" Q20_DENIALS_LOGCAT="$T/logcat" LC_ALL=C "$shell" "$HERE/../denials.sh" |
		counts > "$T/got"
	if counts "$T/want" | cmp -s - "$T/got"; then
		echo "ok: denials.sh under $shell"
	else
		echo "FAIL: denials.sh under $shell" >&2
		counts "$T/want" | diff - "$T/got" >&2
		rc=1
	fi
done
[ "$ran" -gt 0 ] || { echo "no shell found" >&2; exit 1; }
exit $rc
