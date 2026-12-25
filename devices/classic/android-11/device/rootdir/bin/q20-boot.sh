#!/system/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# BlackBerry Classic (Q20): boot helper script. Installed as /vendor/bin/q20-boot.sh
# The q20-* services of init.classic.rc call it as "/system/bin/sh /vendor/bin/q20-boot.sh <action>"
# (userdebug, seclabel su); acm-guard is called from init.classic.dev.rc, which a standard image
# does not have.
# Why a script file: init expands '$' inside service arguments as a property reference, so shell
# variables and command substitution cannot be written directly in an rc file.
#
# Actions
#   stayon      keep the screen from turning off by itself (for as long as no input device can wake
#               it): 60 seconds after boot mWakefulness became Asleep and, without an input device,
#               the phone could not be woken.
#   stayon-off  put those two settings back to the AOSP defaults (command line androidboot.q20.stayon=0).
#   anim        set the window, transition and animator scales to 0.5 once; persist.vendor.q20.anim
#               records it, so the user's later choice stays (not with androidboot.q20.anim=1).
#   suw-skip    skip the LineageOS setup wizard (and the Google one when present). A Google account
#               is then added in Settings → Accounts.
#   wdt-guard   reboot cleanly before q20_wdt_max seconds of the command line have passed. Started
#               only when /data is the card (ext4).
#   data-prep   format p4 as ext4 without BLKDISCARD when it is blank (default with data=sd; does
#               not run with androidboot.q20.mkfs=fsmgr).
#   data-check  after the mount_all of data=sd, verify /data and fall back to tmpfs when the card
#               did not mount.
#   data-grow   (fork, internal storage) before that mount_all: when the installer has made
#               userdata.img bigger, check the ext4 file system and grow it to the device.
#   gsf-id      (by hand) show the Google Services Framework ID as a notification on the phone's
#               screen only. The value is not printed to the shell or the log.
#   acm-guard   restore the ACM serial gadget configuration when it changes or is disabled (started
#               only with androidboot.q20.usb=acm on the command line). Does nothing in any other
#               image or boot.
#   wifi-mac    fix the Wi-Fi address to a locally administered one that differs per phone (the
#               NVRAM file carries the same placeholder address on every phone).
#   firmware-import  check BB10's Wi-Fi, Bluetooth and GPU files in the card's firmware area against
#               the vendor image's list and put those that match into /mnt/vendor/q20-firmware.
#   marker check|ok-later|ok|next-bbos|power-off|update  (fork, internal storage) the boot chooser's markers:
#               tell BB10's boot chooser that this start went fine, that the next start of BB10 stays on
#               BB10 ("Restart to BB10" in the power menu), that it turns the phone off, or that it puts an
#               update of Android in place. See the action below.

case "$1" in
stayon)
	# 7 = any of AC|USB|wireless power (BatteryManager.BATTERY_PLUGGED_*), the value
	# `svc power stayon true` writes.
	# PowerManagerService sets mStayOn only while power is connected. That verdict depends on the
	# health HAL, so the screen-off timeout is also set to the largest value
	# (getScreenOffTimeoutLocked, long arithmetic).
	cmd settings put global stay_on_while_plugged_in 7
	cmd settings put system screen_off_timeout 2147483647
	# Wake it if it is already asleep. Changing the settings alone does not.
	cmd input keyevent KEYCODE_WAKEUP
	;;
stayon-off)
	cmd settings put global stay_on_while_plugged_in 0
	cmd settings put system screen_off_timeout 60000
	;;
anim)
	[ "$(getprop persist.vendor.q20.anim)" = 0.5 ] && exit 0
	cmd settings put global window_animation_scale 0.5 &&
	cmd settings put global transition_animation_scale 0.5 &&
	cmd settings put global animator_duration_scale 0.5 &&
	setprop persist.vendor.q20.anim 0.5
	;;
suw-skip)
	# Leave it alone when already done (from the second boot on, when /data is the card).
	if [ "$(cmd settings get secure user_setup_complete)" = 1 ] &&
	   [ "$(cmd settings get global device_provisioned)" = 1 ]; then
		exit 0
	fi
	cmd settings put secure user_setup_complete 1
	cmd settings put global device_provisioned 1
	# The wizard is already up as HOME. Disabling the package takes that activity down and the
	# launcher becomes HOME.
	# To undo: pm enable org.lineageos.setupwizard (and set the two settings above to 0).
	cmd package disable-user --user 0 org.lineageos.setupwizard
	# The Google setup wizard (present only with Q20_GMS_SET=full) grabs HOME as well. Disable it
	# only when it exists.
	# To undo: pm enable com.google.android.setupwizard
	if [ -n "$(cmd package path com.google.android.setupwizard 2>/dev/null)" ]; then
		cmd package disable-user --user 0 com.google.android.setupwizard
	fi
	cmd input keyevent KEYCODE_HOME
	;;
wdt-guard)
	# The kernel (board-q20.c) stops petting the AP watchdog once q20_wdt_max seconds of uptime have
	# passed, and the bite follows within 45 seconds.
	# A bite with the card's ext4 mounted is not a clean shutdown. Go down before that through
	# init's reboot path (stop services → umount).
	# Do nothing when q20_wdt_max is absent, 0 (pet for ever) or at most 600 (a deadline made short
	# on purpose for a test).
	max=$(tr ' ' '\n' < /proc/cmdline | sed -n 's/^q20_wdt_max=\([0-9][0-9]*\)$/\1/p' | tail -n 1)
	[ -n "$max" ] || exit 0
	[ "$max" -gt 600 ] || exit 0
	limit=$((max - 180))
	while :; do
		up=$(cut -d. -f1 /proc/uptime)
		[ "$up" -ge "$limit" ] && break
		sleep 20
	done
	echo "q20-wdt-guard: uptime $up s >= $limit s, clean reboot before the watchdog deadline q20_wdt_max=$max" > /dev/kmsg
	setprop sys.powerctl reboot
	;;
data-prep)
	# The commands of the formattable path of fs_mgr (fs_mgr_format.cpp), plus -E nodiscard.
	# By default mke2fs issues BLKDISCARD over the whole device (mke2fs.c). SD erase has never been
	# exercised on this board.
	# The device of /data in the fstab: mmcblk0p4 on the microSD card, dm-2 on the eMMC (fork).
	dev=$(awk '$2 == "/data" { print $1; exit }' /vendor/etc/fstab.classic)
	[ -n "$dev" ] || dev=/dev/block/mmcblk0p4
	[ -b "$dev" ] || exit 0
	# Format only when the first 4096 bytes are all zero. partition_wiped() of fs_mgr (libcutils
	# partition_utils.cpp) also counts all-0xff as blank. That case is skipped here and left to the
	# mount_all that follows.
	if [ -n "$(head -c 4096 "$dev" | od -An -v -tx1 | tr -d ' \n0')" ]; then
		exit 0
	fi
	echo "q20-data-prep: $dev is blank, mke2fs -E nodiscard" > /dev/kmsg
	/system/bin/mke2fs -t ext4 -b 4096 -E nodiscard "$dev" || {
		echo "q20-data-prep: mke2fs failed" > /dev/kmsg
		exit 1
	}
	/system/bin/e2fsdroid -e -a /data "$dev"
	echo "q20-data-prep: done rc=$?" > /dev/kmsg
	;;
data-grow)
	# Fork, installation on the internal storage. The installer can make BB10's userdata.img bigger in place
	# (installer/README.md, "Growing the user data"); the device-mapper device of /data (dm-2) is then longer than the
	# ext4 file system on it. Before /data is mounted (init.classic.rc runs this right before the mount_all of data=sd),
	# the file system is checked (e2fsck -f -p) and grown to the end of the device (resize2fs), once: afterwards the
	# sizes match and nothing is done. Only a dm device is looked at (the card's p4 never changes size), and only an
	# ext4 file system (a blank device is left to data-prep and mount_all). When the check finds more than it may repair
	# on its own, nothing is grown. When resize2fs fails, the file system is checked again and mounted as it is: until
	# then resize2fs has written nothing that the old size needs. One kernel log line says what was done.
	# Sizes are counted in sectors and blocks: the shell's arithmetic is 32 bits wide.
	dev=$(awk '$2 == "/data" { print $1; exit }' /vendor/etc/fstab.classic)
	say() { echo "q20-data-grow: $*" > /dev/kmsg; }
	case "$dev" in /dev/block/dm-[0-9]*) ;; *) exit 0 ;; esac
	[ -e "$dev" ] || { say "no $dev"; exit 0; }
	# the ext4 superblock, at byte 1024: block count (low and high 32 bits) at 1028 and 1360, the block size as
	# 1024 << n at 1048, the magic 0xef53 at 1080
	rd32() { od -An -v -t u4 -j "$1" -N 4 "$dev" 2>/dev/null | tr -d ' \n'; }
	if [ "$(od -An -v -t x2 -j 1080 -N 2 "$dev" 2>/dev/null | tr -d ' \n')" != ef53 ]; then
		say "$dev holds no ext4 file system: nothing to grow"
		exit 0
	fi
	blocks=$(rd32 1028)
	hi=$(rd32 1360)
	lbs=$(rd32 1048)
	case "$blocks:$hi:$lbs" in
	[1-9]*:0:[012]) ;;
	*) say "$dev: superblock values not understood (blocks=$blocks hi=$hi log_block_size=$lbs): nothing done"; exit 0 ;;
	esac
	# sectors per block: (1024 << n) / 512
	spb=$((2 << lbs))
	sectors=$(cat "/sys/block/${dev##*/}/size" 2>/dev/null)
	case "$sectors" in "" | *[!0-9]*) say "no size for $dev: nothing done"; exit 0 ;; esac
	want=$((sectors / spb))
	if [ "$want" -le "$blocks" ]; then
		say "$dev: the file system fills the device ($blocks blocks of $((spb * 512)) bytes): nothing to do"
		exit 0
	fi
	say "$dev: $want blocks on the device, $blocks in the file system: e2fsck -f -p, then resize2fs"
	/system/bin/e2fsck -f -p "$dev" > /dev/kmsg 2>&1
	rc=$?
	# 0: clean, 1: repaired on its own; anything else wants a person
	if [ "$rc" -gt 1 ]; then
		say "e2fsck -f -p ended with $rc: not grown, the file system is left as it is"
		exit 1
	fi
	# -f: resize2fs refuses a file system whose last check is older than its last mount ("Please run 'e2fsck -f'
	# first"), and here that is always so. The phone has no clock before the mount: at every boot the time starts
	# at zero, and e2fsck does not record a check made at a time before 2010 (E2F_FLAG_TIME_INSANE). So "Last
	# checked" stays at the moment the file system was made, 13 s into its first boot, while every boot leaves a
	# "Last mount time" of about 23 s (a phone on 2026-12-11: resize2fs ended with 1 right after the check, and
	# userdata stayed at its old size). The check above has just passed, which is all that refusal asks for.
	/system/bin/resize2fs -f "$dev" > /dev/kmsg 2>&1
	rc=$?
	if [ "$rc" != 0 ]; then
		say "resize2fs ended with $rc: checking the file system again, it stays at $blocks blocks"
		/system/bin/e2fsck -f -p "$dev" > /dev/kmsg 2>&1
		say "e2fsck -f -p after the failed resize ended with $?"
		exit 1
	fi
	say "$dev: grown from $blocks to $(rd32 1028) blocks"
	;;
data-check)
	# Runs right after mount_all in "on late-fs && property:vendor.q20.data=sd" of init.classic.rc.
	# sd when card p4 is mounted read-write on /data. Otherwise the same tmpfs as data=ram is
	# mounted (the data of that boot is lost at reboot).
	# The device of /data in the fstab: mmcblk0p4 on the microSD card, dm-2 on the eMMC (fork).
	dev=$(awk '$2 == "/data" { print $1; exit }' /vendor/etc/fstab.classic)
	[ -n "$dev" ] || dev=/dev/block/mmcblk0p4
	say() { echo "q20-data-check: $*" > /dev/kmsg; }
	# The fourth field of /proc/mounts holds the options. The line must start with rw there.
	line=$(grep " /data " /proc/mounts | tail -n 1)
	case "$line" in
	"$dev /data ext4 rw"*)
		setprop vendor.q20.data_state sd
		say "/data = $dev ext4 rw"
		exit 0
		;;
	esac
	say "/data is not the card ($dev) read-write: '${line:-not mounted}'. falling back to tmpfs; this boot's data is lost at reboot"
	mount -t tmpfs -o nosuid,nodev,noatime,mode=0771,uid=1000,gid=1000,size=640m tmpfs /data || {
		say "tmpfs mount failed"
		exit 1
	}
	restorecon /data 2>/dev/null
	if [ -n "$(getprop ro.crypto.state)" ]; then
		# init has already raised nonencrypted (for example the device is absent, so mount_all
		# skipped it and ended in success).
		setprop vendor.q20.data_state ram-fallback
	else
		# mount_all failed, so init raised neither ro.crypto.state nor nonencrypted. Satisfy the
		# condition of zygote-start; the property action of init.classic.rc then raises
		# nonencrypted (class_start main and late_start).
		setprop ro.crypto.state unsupported
		setprop vendor.q20.data_state ram-fallback-trigger
	fi
	say "fallback done: data_state=$(getprop vendor.q20.data_state) ro.crypto.state=$(getprop ro.crypto.state)"
	;;
gsf-id)
	# The GSF ID to enter on the registration page for uncertified devices
	# (https://www.google.com/android/uncertified/). It identifies the phone, so it must not end up
	# in a log or a file.
	# The value is not printed to the shell; it is shown only as a notification (tag q20-gsf) on the
	# phone's screen, where the user reads it and registers it by hand.
	# The value exists only after GSF has finished its first check-in (a few minutes after the
	# network comes up). When done, swipe the notification away on the screen (cmd notification of
	# 12L has no command to remove one: see the command list in NotificationShellCmd.java).
	# The database that holds the value is on the GSF side or on the GMS side, depending on the GMS
	# version. Both are tried.
	# Note: clearing the app data of GSF (pm clear com.google.android.gsf) produces a new ID, which
	# then has to be registered again.
	id=
	for db in /data/data/com.google.android.gsf/databases/gservices.db \
		/data/user/0/com.google.android.gms/databases/gservices.db; do
		[ -f "$db" ] || continue
		v=$(sqlite3 "$db" "select value from main where name='android_id';" 2>/dev/null | tail -n 1)
		case "$v" in
		''|*[!0-9]*) ;;
		*) id=$v; break ;;
		esac
	done
	[ -n "$id" ] || { echo "gsf-id: no ID yet (before the first check-in). Wait a few minutes after Wi-Fi connects and try again" >&2; exit 1; }
	cmd notification post -t "GSF ID (for uncertified-device registration, decimal)" q20-gsf "$id" > /dev/null 2>&1 ||
		{ echo "gsf-id: could not post the notification" >&2; exit 1; }
	echo "gsf-id: posted as a notification on the phone's screen (${#id} digits). The value is not printed here"
	;;
acm-guard)
	# Writes again the values of "on init && property:ro.boot.q20.usb=acm" in init.classic.dev.rc.
	# No known path changes this configuration (sys.usb.configfs=2 puts the AOSP gadget rules to
	# sleep). This is insurance against losing the shell to an unknown one. Every restore makes USB
	# enumerate again, so the count is capped at five.
	# Only in a dev image booted with androidboot.q20.usb=acm. init starts it only under these two
	# conditions and only a dev image defines its service (init.classic.dev.rc); this is a second
	# check of the same, for a start that reaches the script another way (upstream 0217f42). Both
	# properties are read-only after boot (/vendor/build.prop and the kernel command line).
	if [ "$(getprop ro.vendor.q20.flavour)" != dev ] || [ "$(getprop ro.boot.q20.usb)" != acm ]; then
		echo "q20-acm-guard: not a dev image booted with androidboot.q20.usb=acm, nothing done" > /dev/kmsg
		exit 1
	fi
	g=/sys/class/android_usb/android0
	n=0
	while [ "$n" -lt 5 ]; do
		sleep 10
		f=$(cat $g/functions 2>/dev/null)
		e=$(cat $g/enable 2>/dev/null)
		# Leave it alone when the read failed (empty value).
		[ -n "$f" ] && [ -n "$e" ] || continue
		[ "$f" = acm ] && [ "$e" = 1 ] && continue
		n=$((n + 1))
		echo "q20-acm-guard: gadget functions='$f' enable=$e, restoring acm ($n/5)" > /dev/kmsg
		echo 0 > $g/enable
		echo 0525 > $g/idVendor
		echo a4a7 > $g/idProduct
		echo 2 > $g/bDeviceClass
		echo 0 > $g/bDeviceSubClass
		echo 0 > $g/bDeviceProtocol
		echo tty > $g/f_acm/acm_transports
		echo acm > $g/functions
		echo 1 > $g/enable
	done
	echo "q20-acm-guard: gave up after 5 restores" > /dev/kmsg
	;;
wifi-mac)
	# The firmware takes the macaddr= of the NVRAM file as its own address (on the phone it came up
	# with the placeholder address, which means the chip's OTP holds no address).
	# Every time wlan0 is brought up, bcmdhd downloads the file named by
	# /sys/module/bcmdhd/parameters/nvram_path to the chip (dhd_linux.c: a value there is moved to
	# nv_path and cleared). So a copy with only the macaddr= line changed is kept in /data and its
	# path is written there. The placeholder address is not used anywhere. The address exists in
	# this one file only (it is not logged).
	#   /data on the card (ext4)   made once from /dev/urandom and kept.
	#   /data on tmpfs (ram)       /data is empty on every boot, so the address is derived from the
	#                              SHA-256 of the SD card's CID (same card, same address; the CID
	#                              itself is not kept).
	# The first byte gets the locally administered bit (0x02) set and the group bit (0x01) cleared.
	# Not done when: androidboot.q20.wifimac=fw; androidboot.wifimacaddr= is on the kernel command
	# line (the kernel writes that value to the chip); firmware or driver are absent. On failure
	# nvram_path is left alone: it names the checked file of firmware-import (the placeholder
	# address).
	src=/mnt/vendor/q20-firmware/nvram_net.txt
	dir=/data/vendor/wifi
	dst=$dir/q20-nvram_net.txt
	par=/sys/module/bcmdhd/parameters/nvram_path
	say() { echo "q20-wifi-mac: $*" > /dev/kmsg; }
	[ "$(getprop ro.boot.q20.wifimac)" = fw ] && { say "androidboot.q20.wifimac=fw, firmware address kept"; exit 0; }
	[ -n "$(getprop ro.boot.wifimacaddr)" ] && { say "androidboot.wifimacaddr is set, the kernel applies it"; exit 0; }
	[ -f "$src" ] || { say "no $src (no checked Wi-Fi calibration file: see firmware-import)"; exit 0; }
	[ -e "$par" ] || { say "no $par (kernel without bcmdhd)"; exit 0; }
	[ -d "$dir" ] || { say "no $dir"; exit 1; }
	[ "$(grep -c '^macaddr=' "$src")" = 1 ] || { say "$src has no single macaddr= line, left alone"; exit 1; }
	hex='[0-9a-f][0-9a-f]'
	pat="$hex:$hex:$hex:$hex:$hex:$hex"
	mac=
	how=kept
	if [ -f "$dst" ]; then
		mac=$(sed -n "s/^macaddr=\($pat\).*/\1/p" "$dst" | head -n 1)
	fi
	if [ -z "$mac" ]; then
		h=
		# With data=ram, or on a data=sd boot that fell back to tmpfs (data-check), /data does not
		# persist, so the address is derived from the card's CID.
		if { [ "$(getprop vendor.q20.data)" = ram ] || [ "$(getprop vendor.q20.data_state)" != sd ]; } &&
		   [ -r /sys/block/mmcblk0/device/cid ]; then
			h=$( (echo q20-wifi-mac-v1; cat /sys/block/mmcblk0/device/cid) | sha256sum | cut -c1-12)
			how=card
		fi
		case "$h" in
		[0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f]) ;;
		*)
			h=$(od -An -v -N6 -tx1 /dev/urandom | tr -d ' \n')
			how=random
			;;
		esac
		[ "${#h}" = 12 ] || { say "could not make an address"; exit 1; }
		# 252 = 0xfc. Hex parsing is left to printf (shells differ in their support for 0x arithmetic).
		b0=$(printf '%d' "0x$(echo "$h" | cut -c1-2)")
		b0=$(( (b0 & 252) | 2 ))
		mac=$(printf '%02x:%s:%s:%s:%s:%s' "$b0" "$(echo "$h" | cut -c3-4)" "$(echo "$h" | cut -c5-6)" \
			"$(echo "$h" | cut -c7-8)" "$(echo "$h" | cut -c9-10)" "$(echo "$h" | cut -c11-12)")
	fi
	# The copy is made again from the checked NVRAM file on every boot (it follows a changed file
	# on the card). Only the address line differs.
	# A CR at the end of the line (the source file may have CRLF line ends) stays: only the hex
	# digits and ':' of the value are replaced.
	umask 077
	sed "s/^macaddr=[0-9A-Fa-f:]*/macaddr=$mac/" "$src" > "$dst.tmp" || { say "write failed"; rm -f "$dst.tmp"; exit 1; }
	if [ "$(grep -c "^macaddr=$mac" "$dst.tmp")" != 1 ] ||
	   [ "$(wc -l < "$dst.tmp")" != "$(wc -l < "$src")" ]; then
		say "the copy does not look right, left alone"
		rm -f "$dst.tmp"
		exit 1
	fi
	# The reader opens it with the credentials of the process that brings wlan0 up (HAL = user wifi;
	# dhd_open → firmware and NVRAM download).
	chown wifi:wifi "$dst.tmp"
	chmod 0440 "$dst.tmp"
	mv -f "$dst.tmp" "$dst" || { say "rename failed"; exit 1; }
	echo "$dst" > "$par" || { say "could not write $par"; exit 1; }
	say "nvram_path -> $dst (locally administered address, $how)"
	;;
firmware-import)
	# BB10's own Wi-Fi firmware, Wi-Fi calibration (NVRAM) file, Bluetooth patch file, and GPU microcode for chips of
	# patch level 5. No image carries them: they are BlackBerry's, Broadcom's and Qualcomm's and may not be passed on.
	# The installer copies them on the phone into the firmware area of the card, MiB 1 to 3, outside every partition
	# (installer/phone/firmware.sh describes the format). Fork, installation on the internal storage: the area is the
	# file firmware.img in BB10's /var, which q20-emmc-init maps read-only as dm-3, from its first byte; the eMMC fstab
	# (/data on dm-2) tells the two apart. Here each file named there is checked against $pins of the
	# vendor image, and only a file whose sha256 and size are a line there is put into $dst (a tmpfs that
	# init.classic.rc makes read-only after this step). A development image may carry the files itself
	# (Q20_FIRMWARE_IN_IMAGE): for a slot the card does not provide, that copy is taken after the same check. A file
	# that is absent or differs is not put there:
	#   Wi-Fi      the driver finds no firmware when wlan0 is brought up, and the Wi-Fi switch turns off again
	#   Bluetooth  libbt finds no patch file and runs the chip on its ROM firmware (hardware.c)
	#   GPU        no effect on a normal boot: the kernel has the microcode of the Classic's chip id (2.2.0.6) built
	#              in. With board_q20_gpu.chipid set to patch level 5, kgsl asks ueventd for a225p5_pm4.fw
	#              (firmware_directories in ueventd.classic.rc), gets none, and the open of /dev/kgsl-3d0 fails
	# bcmdhd's firmware_path and nvram_path are pointed into $dst whatever the result, so that the driver never
	# reads an unchecked file (the test kernel's defaults name /vendor/etc/wifi); "wifi-mac" later points
	# nvram_path at its per-phone copy of the checked file.
	# Result per slot: vendor.q20.firmware.<slot> = ok, absent or differs, and one kernel log line.
	#
	# init waits for this step, and gives it a time (timeout_period of q20-firmware in init.classic.rc): when that is
	# over it ends the step with everything it has started. "firmware-import again" follows in any case. It has nothing
	# to do when the first run got to its end (vendor.q20.firmware.step = done), otherwise it does all of it once more.
	#
	# The Adreno user-space driver (fork). An image built with Q20_GPU_DRIVER_IN_IMAGE=false (every standard image)
	# carries none of its files: their source states no licence that allows passing them on. The installer fetches
	# them, compresses each with gzip and has BB10 put them into further slots of the same area (adreno-*, after
	# the four above). Here each is unpacked into $gdst, an exec tmpfs that init.classic.rc makes read-only after
	# this step, and the driver is kept only when every file of $gpins is there with its sha256 and size;
	# otherwise $gdst is left empty. The vendor image has a link per file into $gdst (gpu-driver/Android.mk).
	# vendor.q20.gpu.driver says what was found:
	#   image       the image carries the files itself (a development build); nothing is unpacked
	#   ok          all files came from the area and match
	#   absent      the area has none of them (installed with --without-gpu-driver, or no installer ran)
	#   incomplete  some are missing or differ; none is kept
	# The graphics path: androidboot.q20.gfx=adreno needs the driver, and /dev/kgsl-3d0 from the kernel. Its GPU
	# chain (board-q20-gpu.c) starts 8 s into the boot and has ended when this step runs; it registers no device for
	# a GPU that BB10 left in a state it does not get out of, and surfaceflinger would then die at every start.
	# Without the one (absent or incomplete) or the other the copy of the switch that init acts on, vendor.q20.gfx,
	# is sw after this step, vendor.q20.gfx.fallback is 1, and the kernel log says so: the phone then renders with
	# SwiftShader, as an image without the driver always did. init.classic.rc takes its graphics actions from
	# vendor.q20.gfx after this step (late-fs and later). The next start asks for adreno again. The two properties
	# say sw from the first moment on and adreno only when all is there, so that a step that init has to end leaves
	# a phone that draws slowly and not one without a picture.
	disk=/dev/block/mmcblk0
	skip=1
	where="on the card"
	if [ "$(awk '$2 == "/data" { print $1; exit }' /vendor/etc/fstab.classic 2>/dev/null)" = /dev/block/dm-2 ]; then
		disk=/dev/block/dm-3
		skip=0
		where="in the eMMC file (dm-3)"
	fi
	pins=/vendor/etc/q20-firmware.txt
	dst=/mnt/vendor/q20-firmware
	par=/sys/module/bcmdhd/parameters
	say() { echo "q20-firmware: $*" > /dev/kmsg; }
	if [ "$2" = again ]; then
		[ "$(getprop vendor.q20.firmware.step)" = done ] && exit 0
		say "the first run did not get to its end: once more"
		# What it had read may be wrong in memory and right on the disk.
		echo 1 > /proc/sys/vm/drop_caches
	fi
	gfx=$(getprop vendor.q20.gfx)
	[ "$(getprop vendor.q20.gfx.fallback)" = 1 ] && gfx=adreno
	if [ "$gfx" = adreno ]; then
		setprop vendor.q20.gfx sw
		setprop vendor.q20.gfx.fallback 1
	fi
	[ -e "$par/firmware_path" ] && echo "$dst/bcmdhd_sta.bin" > "$par/firmware_path"
	[ -e "$par/nvram_path" ] && echo "$dst/nvram_net.txt" > "$par/nvram_path"
	[ -d "$dst" ] || { say "no $dst"; exit 1; }
	[ -f "$pins" ] || { say "no $pins"; exit 1; }
	area=$dst/.area
	part=$dst/.part
	rm -f "$area" "$part"
	umask 022
	# (The first line is compared by grep, not in a command substitution: a blank area is zero bytes.)
	if ! dd if="$disk" of="$area" bs=1048576 skip=$skip count=3 2>/dev/null ||
	   ! head -c 4096 "$area" 2>/dev/null | head -n 1 | grep -q -a -x -F "bb2droid-firmware-area 1"; then
		say "no firmware area $where"
		rm -f "$area"
	fi
	# <slot> <sha256> <size> is a line of $pins
	pinned() { grep -q -x -F "$1 $2 $3" "$pins"; }
	# the name(s) a slot's file has in $dst
	names() {
		case $1 in
		wifi-fw) echo bcmdhd_sta.bin bcmdhd_apsta.bin ;;
		wifi-cal) echo nvram_net.txt ;;
		bt-patch) echo BCM4334B0.hcd ;;
		gpu-pm4p5) echo a225p5_pm4.fw ;;
		esac
	}
	# a checked file -> all names of its slot; when one copy fails, none of them is left
	place() {
		for n in $(names "$1"); do
			cp "$2" "$dst/$n" && continue
			for n in $(names "$1"); do rm -f "$dst/$n"; done
			return 1
		done
	}
	for slot in wifi-fw wifi-cal bt-patch gpu-pm4p5; do
		state=absent
		line=
		# Offsets are multiples of 4096 inside the area, sizes at least 1 byte; no leading zeros (a shell would
		# read them as octal).
		[ -f "$area" ] &&
			line=$(head -c 4096 "$area" 2>/dev/null | grep -a -E "^$slot [1-9][0-9]{3,6} [1-9][0-9]{0,6} [0-9a-f]{64}\$" | head -n 1)
		if [ -n "$line" ]; then
			set -- $line
			state=differs
			if [ $(($2 % 4096)) = 0 ] && [ $(($2 + $3)) -le 3145728 ]; then
				tail -c +$(($2 + 1)) "$area" 2>/dev/null | head -c "$3" > "$part"
				sum=$(sha256sum "$part" | cut -d' ' -f1)
				pinned "$slot" "$sum" "$3" && place "$slot" "$part" && state=ok
			fi
		fi
		if [ "$state" != ok ]; then
			case $slot in
			wifi-fw) src=/vendor/etc/wifi/bcmdhd_sta.bin ;;
			wifi-cal) src=/vendor/etc/wifi/nvram_net.txt ;;
			bt-patch) src=/vendor/firmware/BCM4334B0.hcd ;;
			gpu-pm4p5) src=/vendor/firmware/a225p5_pm4.fw ;;
			esac
			if [ -f "$src" ]; then
				sum=$(sha256sum "$src" | cut -d' ' -f1)
				size=$(wc -c < "$src")
				if pinned "$slot" "$sum" $size && place "$slot" "$src"; then state=ok; else state=differs; fi
			fi
		fi
		rm -f "$part"
		setprop "vendor.q20.firmware.${slot%-*}_${slot#*-}" "$state"
		say "$slot $state"
	done
	gpins=/vendor/etc/q20-gpu-driver.txt
	gdst=/mnt/vendor/q20-gpu
	gpu=absent
	if [ -f /vendor/lib/egl/libEGL_adreno.so ] && [ ! -L /vendor/lib/egl/libEGL_adreno.so ]; then
		gpu=image
	elif [ -d "$gdst" ] && [ -f "$gpins" ]; then
		got=0
		bad=0
		while read -r slot sum size path; do
			case $slot in adreno-*) ;; *) continue ;; esac
			name=${path##*/}
			state=absent
			line=
			[ -f "$area" ] &&
				line=$(head -c 4096 "$area" 2>/dev/null | grep -a -E "^$slot [1-9][0-9]{3,6} [1-9][0-9]{0,6} [0-9a-f]{64}\$" | head -n 1)
			if [ -n "$line" ]; then
				set -- $line
				state=differs
				if [ $(($2 % 4096)) = 0 ] && [ $(($2 + $3)) -le 3145728 ]; then
					tail -c +$(($2 + 1)) "$area" 2>/dev/null | head -c "$3" | gzip -d -c > "$gdst/.part" 2>/dev/null
					if [ "$(wc -c < "$gdst/.part")" = "$size" ] &&
					   [ "$(sha256sum "$gdst/.part" | cut -d' ' -f1)" = "$sum" ] &&
					   mv "$gdst/.part" "$gdst/$name"; then
						state=ok
					fi
				fi
			fi
			rm -f "$gdst/.part"
			if [ "$state" = ok ]; then got=$((got + 1)); else bad=$((bad + 1)); say "gpu driver $slot $state"; fi
		done < "$gpins"
		if [ $got -gt 0 ] && [ $bad = 0 ]; then
			gpu=ok
			for f in "$gdst"/*; do [ -f "$f" ] && chmod 0644 "$f"; done
		else
			[ $got -gt 0 ] && gpu=incomplete
			for f in "$gdst"/*; do [ -f "$f" ] && rm -f "$f"; done
		fi
	fi
	setprop vendor.q20.gpu.driver "$gpu"
	say "gpu driver $gpu"
	if [ "$gfx" = adreno ]; then
		why="GPU driver $gpu"
		if [ "$gpu" = ok ] || [ "$gpu" = image ]; then
			why=
			n=0
			while [ ! -e /dev/kgsl-3d0 ]; do
				# the chain has ended with an error, or 15 s have passed
				if [ $n -ge 150 ] || grep -q '^state: idle, last step [a-z]* rc -' /proc/q20_gpu 2>/dev/null; then
					why="no /dev/kgsl-3d0, chain $(sed -n 's/^state: //p' /proc/q20_gpu 2>/dev/null | head -n 1)"
					break
				fi
				sleep 0.1
				n=$((n + 1))
			done
		fi
		if [ -n "$why" ]; then
			say "androidboot.q20.gfx=adreno asked, $why: graphics fall back to sw (SwiftShader)"
		else
			setprop vendor.q20.gfx.fallback 0
			setprop vendor.q20.gfx adreno
		fi
	fi
	rm -f "$area"
	for f in "$dst"/*; do [ -f "$f" ] && chmod 0444 "$f"; done
	setprop vendor.q20.firmware.step done
	exit 0
	;;
marker)
	# Fork, installation on the internal storage (bb10/boot-chooser/README.md, "Markers on the internal storage").
	# BB10's file /var/bb2droid/emmc/marker.img (1 MiB) is mapped by q20-emmc-init as the device-mapper device named
	# marker, writable: the kernel's write fence lets its sectors through, as it does userdata's. Sector 0 holds the
	# installer's header, the line "bb2droid-marker 1" and the line "key <K>", K being the boot chooser's secret marker
	# key (state/marker.key on BB10). A marker is one line at the start of its own sector, zero bytes after it, with a
	# new nonce each time and the token sha256("<K>:<purpose>:<nonce>"):
	#   sector 1  b2dok v1 n=<nonce> t=<token of ok>              this start of Android went fine: the chooser sets
	#             its failure count to 0, so that its automatic start (auto=1) keeps going
	#   sector 2  b2dnext v1 bbos n=<nonce> t=<token of next-bbos>  the next start of BB10 stays on BB10
	#             b2dnext v1 off up=<s> n=<nonce> t=<token of next-off:<s>>  the next start of BB10 turns the phone
	#             off. <s> = seconds since Linux started: with its own time of the launch the chooser knows how long ago
	#             that was, whatever Android's clock says, and does not act on an old request
	#             b2dnext v1 update up=<s> plan=<p> len=<l> n=<nonce> t=<token of next-update:<s>:<p>:<l>>  the next
	#             start of BB10 puts an update of Android in place (docs/update-from-android.md). Its plan is in this
	#             device from sector 64 on, <l> bytes with the SHA-256 <p>
	# One line the other way, from BB10 and without a token, because nothing depends on it:
	#   sector 3  b2dhave v1 release=<r> flavour=<f> update=<0|1> last=<none|ok|undone>  what is installed (the images do
	#             not say), whether BB10 can take an update from Android, and what became of the last one
	# The chooser reads them at the next start of BB10 and uses each once (it records the nonce; it never writes the file).
	#   check      at boot: vendor.q20.marker = ready (the device and a header with a key), none (no such device: the
	#              card, or an installation from before the marker file) or bad (a header without a key). A power-off
	#              or update request still in sector 2 is cleared: Android runs again, so it is an old one. What sector 3
	#              says goes to vendor.q20.release, vendor.q20.flavour and vendor.q20.update, for the updater app
	#   ok-later   sys.boot_completed=1 has held for 60 s and system_server did not start again meanwhile -> ok. An
	#              update on trial is confirmed with that, and q20-update deletes the parts it kept for the way back
	#   ok         write the ok marker; vendor.q20.marker.ok = written or failed
	#   next-bbos  "Restart to BB10" of the power menu: SystemUI sets sys.q20.bb10next to a request number and restarts
	#              only after sys.q20.bb10next.result says "<number> ok". Writes the ok marker first when this start has
	#              none yet and sys.boot_completed=1 (Android is up, so it started fine), then the next-boot marker
	#   power-off  init's shutdown trigger, which a restart fires too: only when sys.powerctl asks for a shutdown (the
	#              power menu, an empty battery, a high temperature). The kernel cannot switch the phone off: its power
	#              off is a reset into BB10 (q20_power_off in board-q20.c), and the chooser has BB10 turn the phone off.
	#              The started-fine marker first, as for next-bbos
	#   update <p> <l>  for q20-update, which has written the plan: the update marker, the started-fine marker first
	# Each write is read back (fsync first). The key stays inside this shell: echo is a builtin, so it is in no
	# process's arguments, and it is never logged.
	say() { echo "q20-marker: $*" > /dev/kmsg; }
	dev=
	for d in /sys/block/dm-*; do
		[ "$(cat "$d/dm/name" 2>/dev/null)" = marker ] && dev=/dev/block/${d##*/}
	done
	# the header: K, or nothing
	key() {
		K=
		[ -n "$dev" ] || return 1
		[ "$(dd if="$dev" bs=512 count=1 2>/dev/null | tr -d '\000' | sed -n 1p)" = "bb2droid-marker 1" ] || return 1
		K=$(dd if="$dev" bs=512 count=1 2>/dev/null | tr -d '\000' | sed -n 's/^key \([0-9a-f]*\)$/\1/p' | head -n 1)
		[ ${#K} = 64 ] || { K=; return 1; }
	}
	# one marker: <sector> <purpose> <line prefix>. The sector is made in a file of /dev (tmpfs, root) and written at once.
	put() {
		n=$(od -An -v -N32 -tx1 /dev/urandom | tr -d ' \n')
		case $n in *[!0-9a-f]*) n= ;; esac
		[ ${#n} = 64 ] || { say "no nonce"; return 1; }
		t=$(echo -n "$K:$2:$n" | sha256sum | cut -d' ' -f1)
		[ ${#t} = 64 ] || { say "no token"; return 1; }
		line="$3 n=$n t=$t"
		tmp=/dev/.q20-marker.$$
		rm -f "$tmp"
		echo "$line" > "$tmp" || return 1
		dd if="$tmp" of="$dev" bs=512 seek="$1" count=1 conv=sync,notrunc,fsync 2>/dev/null
		rm -f "$tmp"
		[ "$(dd if="$dev" bs=512 skip="$1" count=1 2>/dev/null | tr -d '\000' | sed -n 1p)" = "$line" ] || {
			say "sector $1 does not read back"; return 1; }
		say "$2 written"
	}
	write_ok() {
		if key && put 1 ok "b2dok v1"; then setprop vendor.q20.marker.ok written; return 0; fi
		setprop vendor.q20.marker.ok failed
		say "started fine: not written"
		return 1
	}
	# whole seconds since Linux started
	uptime_s() {
		read -r up _ < /proc/uptime
		up=${up%%.*}
		case $up in "" | *[!0-9]*) up=0 ;; esac
	}
	# the started-fine marker of a start that is up and has none yet
	ok_if_up() {
		if [ "$(getprop vendor.q20.marker.ok)" != written ] && [ "$(getprop sys.boot_completed)" = 1 ]; then
			write_ok
		fi
	}
	case "$2" in
	check)
		if [ -z "$dev" ]; then state=none; elif key; then state=ready; else state=bad; fi
		setprop vendor.q20.marker $state
		say "${dev:-no marker device}: $state"
		[ $state = ready ] || exit 0
		old=
		case $(dd if="$dev" bs=512 skip=2 count=1 2>/dev/null | tr -d '\000' | sed -n 1p) in
		"b2dnext v1 off "*) old=power-off ;;
		"b2dnext v1 update "*) old=update ;;
		esac
		if [ -n "$old" ]; then
			dd if=/dev/zero of="$dev" bs=512 seek=2 count=1 conv=notrunc,fsync 2>/dev/null
			say "an old $old request cleared"
		fi
		set -- $(dd if="$dev" bs=512 skip=3 count=1 2>/dev/null | tr -d '\000' | sed -n \
			'1s/^b2dhave v1 release=\([A-Za-z0-9._-]\{1,47\}\) flavour=\([a-z]\{1,16\}\) update=\([01]\) last=[a-z]*$/\1 \2 \3/p')
		if [ $# = 3 ]; then
			setprop vendor.q20.release "$1"
			setprop vendor.q20.flavour "$2"
			setprop vendor.q20.update "$3"
		fi
		;;
	ok-later)
		c0=$(getprop sys.system_server.start_count)
		sleep 60
		if [ "$(getprop sys.boot_completed)" != 1 ] || [ "$(getprop sys.system_server.start_count)" != "$c0" ]; then
			say "started fine: not written (the boot did not hold for 60 s)"
			exit 0
		fi
		write_ok || exit 1
		/vendor/bin/q20-update confirm
		;;
	ok)
		write_ok || exit 1
		;;
	next-bbos)
		id=$(getprop sys.q20.bb10next)
		case $id in "" | *[!0-9]*) id=0 ;; esac
		if ! key; then
			setprop sys.q20.bb10next.result "$id failed"
			say "next boot BB10: no marker device or header"
			exit 1
		fi
		ok_if_up
		if put 2 next-bbos "b2dnext v1 bbos"; then
			setprop sys.q20.bb10next.result "$id ok"
		else
			setprop sys.q20.bb10next.result "$id failed"
			exit 1
		fi
		;;
	power-off)
		pc=$(getprop sys.powerctl)
		case ${pc%%,*} in
		shutdown | thermal-shutdown) ;;
		*) exit 0 ;;
		esac
		if ! key; then
			say "power off: no marker device or header, the phone restarts into BB10"
			exit 1
		fi
		ok_if_up
		uptime_s
		put 2 "next-off:$up" "b2dnext v1 off up=$up" || exit 1
		;;
	update)
		case ${#3}:$3:$4 in
		64:*[!0-9a-f]*:* | *:*:*[!0-9]* | *:*:) exit 64 ;;
		64:*) ;;
		*) exit 64 ;;
		esac
		if ! key; then
			say "update: no marker device or header"
			exit 1
		fi
		ok_if_up
		uptime_s
		put 2 "next-update:$up:$3:$4" "b2dnext v1 update up=$up plan=$3 len=$4" || exit 1
		;;
	*)
		echo "usage: q20-boot.sh marker check|ok-later|ok|next-bbos|power-off|update" >&2
		exit 64
		;;
	esac
	exit 0
	;;
*)
	echo "usage: q20-boot.sh stayon|stayon-off|anim|suw-skip|wdt-guard|data-prep|data-grow|data-check|acm-guard|wifi-mac|firmware-import|marker|gsf-id" >&2
	exit 64
	;;
esac
