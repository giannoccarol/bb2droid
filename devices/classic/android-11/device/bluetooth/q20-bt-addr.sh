#!/vendor/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# BlackBerry Classic (Q20): chooses the Bluetooth address (BD_ADDR). Installed as /vendor/bin/q20-bt-addr.sh
# Runs once in post-fs-data of init.q20.bluetooth.rc, as user bluetooth in the domain q20_bt_addr
# (only with Q20_WITH_BLUETOOTH=true).
#
# The HAL (android.hardware.bluetooth@1.0-impl) looks for the address in this order
# (hardware/interfaces/bluetooth/1.0/default bluetooth_address.cc):
#   1) the file named by ro.bt.bdaddr_path. On this phone /data/vendor/bluetooth/bdaddr (bluetooth/bluetooth.prop)
#   2) ro.boot.btmacaddr (kernel command line androidboot.btmacaddr=)
#   3) persist.service.bdroid.bdaddr
# With none of the three the HAL dies with "No Bluetooth Address!" (vendor_interface.cc).
# libbt writes the address it is given to the chip with 0xFC01 (USE_CONTROLLER_BDADDR=FALSE). The
# default address of the chip and firmware is not used.
#
# Rules:
#   A  When the kernel command line has a well-formed androidboot.btmacaddr, the file of 1) is
#      removed and the HAL reads 2) directly. (This is the path on which the boot chooser passes
#      the phone's own address from BB10. This script copies that value nowhere.)
#   B  When it is absent or malformed, a local address made once on this phone (bdaddr.local) is
#      copied to the file of 1). The first time it is made from /dev/urandom. The first byte has the
#      locally administered bit (0x02) set and the individual/group bit (0x01) cleared (the same
#      rule as "q20-boot.sh wifi-mac" for Wi-Fi). If the last three bytes (LAP) fall in the range
#      reserved for inquiry, 9E8B00–9E8B3F, another address is drawn.
#      When /data is tmpfs (androidboot.q20.data=ram, or a boot that fell back to it), every boot
#      gets a new address and the pairing data is lost as well.
# The address is never logged.

PATH=/vendor/bin:/vendor/xbin
export PATH
umask 077

dir=/data/vendor/bluetooth
eff=$dir/bdaddr
loc=$dir/bdaddr.local

say() { log -p i -t q20-bt-addr "$*" 2>/dev/null; }

lower() { echo "$1" | tr 'A-F' 'a-f'; }

# Six pairs of lower-case hex digits joined by ':', 17 characters (string_to_bytes of the HAL checks
# for exactly this length), not all zero, and with the individual/group bit of the first byte clear.
valid() {
	case "$1" in
	[0-9a-f][0-9a-f]:[0-9a-f][0-9a-f]:[0-9a-f][0-9a-f]:[0-9a-f][0-9a-f]:[0-9a-f][0-9a-f]:[0-9a-f][0-9a-f]) ;;
	*) return 1 ;;
	esac
	[ "$1" != 00:00:00:00:00:00 ] || return 1
	b=$(printf '%d' "0x${1%%:*}")
	[ $((b & 1)) = 0 ]
}

# Write to a temporary file and rename it. The reader (the HAL) is user bluetooth as well.
put() {
	printf '%s\n' "$1" > "$2.tmp" && chmod 0440 "$2.tmp" && mv -f "$2.tmp" "$2" && return 0
	rm -f "$2.tmp"
	return 1
}

[ -d "$dir" ] || { say "no $dir"; exit 1; }

# --- A: kernel command line ---------------------------------------------------------------------
c=$(lower "$(getprop ro.boot.btmacaddr)")
if [ -n "$c" ]; then
	if valid "$c"; then
		rm -f "$eff"
		say "androidboot.btmacaddr is set, the HAL reads it"
		exit 0
	fi
	say "androidboot.btmacaddr is malformed, ignored"
fi

# --- B: this phone's local address --------------------------------------------------------------
mac=
[ -f "$loc" ] && mac=$(lower "$(head -c 17 "$loc")")
how=kept
if ! valid "$mac"; then
	mac=
	n=0
	while [ -z "$mac" ] && [ $n -lt 8 ]; do
		n=$((n + 1))
		h=$(od -An -v -N6 -tx1 /dev/urandom | tr -d ' \n')
		[ "${#h}" = 12 ] || continue
		case "$(echo "$h" | cut -c7-12)" in
		9e8b[0-3][0-9a-f]) continue ;;
		esac
		# 252 = 0xfc. Hex parsing is left to printf (as in "q20-boot.sh wifi-mac").
		b0=$(printf '%d' "0x$(echo "$h" | cut -c1-2)")
		b0=$(( (b0 & 252) | 2 ))
		mac=$(printf '%02x:%s:%s:%s:%s:%s' "$b0" "$(echo "$h" | cut -c3-4)" "$(echo "$h" | cut -c5-6)" \
			"$(echo "$h" | cut -c7-8)" "$(echo "$h" | cut -c9-10)" "$(echo "$h" | cut -c11-12)")
	done
	valid "$mac" || { say "could not make an address"; exit 1; }
	put "$mac" "$loc" || { say "could not write $loc"; exit 1; }
	how=new
fi
if [ "$(head -c 17 "$eff" 2>/dev/null)" != "$mac" ]; then
	put "$mac" "$eff" || { say "could not write $eff"; exit 1; }
fi
say "locally administered address ($how)"
exit 0
