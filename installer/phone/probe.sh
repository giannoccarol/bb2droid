# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
# shellcheck shell=ksh
#
# Read-only look at the phone before the installer changes anything. Sent after common.sh to a BB10 root shell:
#	sh -s < common.sh+probe.sh
# It writes nothing and runs none of the project's tools. Every answer is a record line (see common.sh):
#	probe result=ok autoroot=0|1                 the three things AutoRoot leaves: /var/rootdata/install.sh,
#	                                             /proc/boot/pathtrust, /var/addons
#	probe-firmware name=<file> size=<bytes>      the two stock programs the watchdog tool is tied to (0 = missing)
#	probe-card node=present|absent               /dev/emmc/sd0 (the size needs sha256-file and is read later)
#	probe-battery pct=<0..100>|unknown           StateOfCharge in BatteryInfo of /pps/services/BattMgr/status
#	probe-space free_kb=<n>|unknown              free space of the file system that holds /var
#	probe-addon state=absent|empty|managed|unmanaged mstate=<manifest state>|none flow=0|1 lock=0|1
#	                                             managed = a manifest is there; unmanaged = the folder has content
#	                                             but no manifest (placed by the developer scripts)
#	probe-legacy found=0|1                       pieces under the names used before the project was renamed
#	probe-others count=<n>                       other add-ons in /var/addons (their names are not reported)
# Never read: /tmp/reset_info.txt, device property objects, network settings, anything that states a serial number,
# PIN or address.

pps_val() { cat "$1" 2>/dev/null | awk -v k="$2" '{ l = $0; if (substr(l, 1, 1) == "[") { b = index(l, "]"); if (b > 0) l = substr(l, b + 1) } i = index(l, ":"); if (i == 0) next; if (substr(l, 1, i - 1) != k) next; r = substr(l, i + 1); j = index(r, ":"); print substr(r, j + 1); exit }'; }

main() {
STEP=probe
need_root
pr_ar=1
[ -f "$RD/install.sh" ] && [ -x "$PT" ] && [ -d /var/addons ] || pr_ar=0
rec "probe result=ok autoroot=$pr_ar"

for pr_f in bide-msm8x60 trustzone-msm8x60; do
	pr_s=$(size_of "/proc/boot/$pr_f")
	is_uint "$pr_s" || pr_s=0
	rec "probe-firmware name=$pr_f size=$pr_s"
done

case $(ls -ln "$CARD" 2>/dev/null | awk 'NR == 1 { print substr($1, 1, 1) }') in
b | c) rec "probe-card node=present" ;;
*) rec "probe-card node=absent" ;;
esac

# Seen on a phone: there is no /pps/services/power/battery; the level is in the JSON value of BatteryInfo.
pr_b=$(awk '{ k = "\"StateOfCharge\":"; i = index($0, k); if (i) { v = substr($0, i + length(k)); n = ""; while (substr(v, 1, 1) ~ /[0-9]/) { n = n substr(v, 1, 1); v = substr(v, 2) } print n; exit } }' /pps/services/BattMgr/status 2>/dev/null < /dev/null)
if is_uint "$pr_b" && [ ${#pr_b} -le 3 ] && [ "$pr_b" -le 100 ]; then rec "probe-battery pct=$pr_b"; else rec "probe-battery pct=unknown"; fi

pr_k=$(df -k /var 2>/dev/null | awk 'NF >= 4 { v = $4 } END { print v }')
if is_uint "$pr_k" && [ ${#pr_k} -le 9 ]; then rec "probe-space free_kb=$pr_k"; else rec "probe-space free_kb=unknown"; fi

pr_st=absent; pr_ms=none; pr_fl=0; pr_lk=0
if [ -e "$A" ]; then
	if [ -f "$MAN" ]; then
		pr_st=managed
		pr_ms=$(man_headget state)
		case $pr_ms in installing | installed | removing) ;; *) pr_ms=bad ;; esac
	elif [ "$(ls -a "$A" 2>/dev/null | awk '$0 != "." && $0 != ".." && $0 != "lock" { n++ } END { print n + 0 }')" = 0 ]; then
		pr_st=empty
	else
		pr_st=unmanaged
	fi
	[ -d "$LOCK" ] && pr_lk=1
	[ -s "$S/run.pid" ] && kill -0 "$(awk 'NR == 1 { print $1 }' "$S/run.pid")" 2>/dev/null && pr_fl=1
fi
rec "probe-addon state=$pr_st mstate=$pr_ms flow=$pr_fl lock=$pr_lk"

pr_lg=0
[ -e /var/addons/q20boot ] && pr_lg=1
for pr_d in /apps/org.q20porting.q20boot.*; do [ -e "$pr_d" ] && pr_lg=1; done
rec "probe-legacy found=$pr_lg"

rec "probe-others count=$(ls /var/addons 2>/dev/null | awk '$0 != "bb2droid" { n++ } END { print n + 0 }')"
exit 0
}

main "$@" < /dev/null
