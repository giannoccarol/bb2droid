#!/system/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# BlackBerry Classic (Q20): boot helper script. Installed as /vendor/bin/q20-boot.sh
# The q20-* services of init.classic.rc call it as "/system/bin/sh /vendor/bin/q20-boot.sh <action>"
# (each action in the domain init.classic.rc names: sepolicy/vendor/q20_boot.te; the dev flavour's acm-adb and
# acm-guard in su, from init.classic.dev.rc, which a standard image does not have).
# Why a script file: init expands '$' inside service arguments as a property reference, so shell
# variables and command substitution cannot be written directly in an rc file.
#
# Actions
#   stayon      keep the screen from turning off by itself (for as long as no input device can wake
#               it): 60 seconds after boot mWakefulness became Asleep and, without an input device,
#               the phone could not be woken.
#   stayon-off  put those two settings back to the AOSP defaults (command line androidboot.q20.stayon=0).
#   suw-skip    skip the LineageOS setup wizard (and the Google one when present). A Google account
#               is then added in Settings → Accounts.
#   wdt-guard   reboot cleanly before q20_wdt_max seconds of the command line have passed. Started
#               only when /data is the card (ext4).
#   data-prep   format p4 as ext4 without BLKDISCARD when it is blank (default with data=sd; does
#               not run with androidboot.q20.mkfs=fsmgr). The file system ends 16 KiB before the
#               end of p4 (room for a crypto footer).
#   data-fstab  before the mount_all of data=sd, choose the fstab it reads: fstab.classic (/data
#               with encryptable=footer) when p4 holds a crypto footer or has room for one,
#               fstab.classic.plain (no encryption flag) otherwise.
#   data-check  after the mount_all of data=sd, verify /data and fall back to tmpfs when the card
#               did not mount. Never when p4 holds a crypto footer.
#   gsf-id      (by hand) show the Google Services Framework ID as a notification on the phone's
#               screen only. The value is not printed to the shell or the log.
#   acm-adb     (dev flavour) put adb beside the USB serial shell: start adbd as root and switch
#               the gadget from the serial port alone to serial port + adb, or back to the serial
#               port alone when adbd does not come up (started only with androidboot.q20.usb=acm
#               on the command line, and not with androidboot.q20.acmadb=0). Does nothing in
#               any other image or boot (acm_mode below).
#   acm-guard   restore the gadget configuration of the USB serial shell (the serial port alone, or
#               serial port + adb once acm-adb has switched) when it changes or is disabled
#               (started only with androidboot.q20.usb=acm on the command line). Does nothing
#               in any other image or boot (acm_mode below).
#   wifi-mac    fix the Wi-Fi address to a locally administered one that differs per phone (the
#               NVRAM file carries the same placeholder address on every phone).
#   firmware-import  check BB10's Wi-Fi, Bluetooth and GPU files in the card's firmware area against
#               the vendor image's list and put those that match into /mnt/vendor/q20-firmware.
#   marker-key-import  put the boot chooser's marker key, which the installer left in the card's
#               firmware area, into /data (once /data is the card's), so that boot-ok can answer.
#   boot-ok-check  after boot has completed: decide whether init mounts the card's first partition
#               for the success marker (vendor.q20.boot_ok=mount). Only with a marker key in /data
#               and only when Android runs from the card.
#   boot-ok     answer the boot chooser's attempt marker B2DTRY.TXT on the card's first partition
#               with the keyed success marker B2DOK.TXT. Writes that one file and nothing else.
#   gpu-rate    (dev flavour) set the GPU's clock to the rate of persist.vendor.q20.gpu_mhz through
#               the test kernel's /proc/q20_gpu, and drop the request when the phone does not run
#               GPU_RATE_HOLD seconds at that rate.
#   cpu-rate    (dev flavour) the same for the two CPU cores' clock, persist.vendor.q20.cpu_mhz and
#               the test kernel's /proc/q20_cpufreq, and publish the clock they run at in
#               vendor.q20.tuner.cpu_mhz (the file is for root only).

# --- userdata on card p4: shared by data-prep, data-fstab and data-check ---------------------------
# The crypto footer of Android's full-disk encryption (fstab flag encryptable=footer) is the last
# 16 KiB of the partition (system/vold/cryptfs.cpp CRYPT_FOOTER_OFFSET 0x4000); it starts with the
# magic 0xD0B5B1C4 and the major version 1, both little-endian. Sizes are counted in 512-byte
# sectors: the shell on the phone (mksh) computes in 32 bits, and a byte count does not fit.
Q20_DATA_DEV=/dev/block/mmcblk0p4
# Size of p4 in sectors. Nothing (status 1) when it cannot be read or is 2 140 000 000 sectors
# (about 1020 GiB) or more: the callers then leave the footer out of their decisions.
data_sectors() {
	q20_s=$(cat /sys/class/block/mmcblk0p4/size 2>/dev/null)
	case "$q20_s" in
	'' | 0* | *[!0-9]*) return 1 ;;
	? | ?? | ??? | ???? | ????? | ?????? | ??????? | ???????? | ?????????) ;;
	1????????? | 20???????? | 21[0-3]???????) ;;
	*) return 1 ;;
	esac
	[ "$q20_s" -gt 64 ] || return 1
	echo "$q20_s"
}
# Hex digits of <count> bytes of p4 from 512-byte sector <sector> on (count at most 512).
data_hex() {
	dd if="$Q20_DATA_DEV" bs=512 skip="$1" count=1 2>/dev/null | head -c "$2" | od -An -v -tx1 | tr -d ' \n'
}
# Status 0 when the last 16 KiB of p4 start with a crypto footer that vold would read.
data_has_footer() {
	q20_n=$(data_sectors) || return 1
	[ "$(data_hex $((q20_n - 32)) 6)" = c4b1b5d00100 ]
}
# Status 0 when the first 4 KiB of p4 are zero (what data-prep and fs_mgr format).
data_is_blank() {
	[ -z "$(head -c 4096 "$Q20_DATA_DEV" | od -An -v -tx1 | tr -d ' \n0')" ]
}
# Status 0 when p4 holds an ext4 superblock whose file system ends at least 16 KiB before the end
# of the partition: the condition of vold for encrypting in place ("Orig filesystem overlaps
# crypto footer region" otherwise).
data_has_room() {
	q20_n=$(data_sectors) || return 1
	# The superblock is the 1024 bytes at offset 1024: s_blocks_count_lo at 0x04, s_log_block_size
	# at 0x18, s_magic at 0x38 (53 ef), s_feature_incompat at 0x60 (bit 0x80 = 64bit), and with
	# that feature s_blocks_count_hi at 0x150. Two hex digits per byte, counted from 1.
	q20_sb=$(data_hex 2 512)
	[ "${#q20_sb}" = 1024 ] || return 1
	[ "$(echo "$q20_sb" | cut -c113-116)" = 53ef ] || return 1
	case "$(echo "$q20_sb" | cut -c49-56)" in
	00000000) q20_spb=2 ;;
	01000000) q20_spb=4 ;;
	02000000) q20_spb=8 ;;
	*) return 1 ;;
	esac
	case "$(echo "$q20_sb" | cut -c193-194)" in
	[89abcdef]?) [ "$(echo "$q20_sb" | cut -c673-680)" = 00000000 ] || return 1 ;;
	esac
	# Little-endian to a number; a count of 2^31 blocks or more is not taken.
	q20_be=$(echo "$q20_sb" | cut -c15-16)$(echo "$q20_sb" | cut -c13-14)$(echo "$q20_sb" | cut -c11-12)$(echo "$q20_sb" | cut -c9-10)
	case "$q20_be" in
	[0-7]???????) ;;
	*) return 1 ;;
	esac
	q20_blocks=$(printf '%d' "0x$q20_be")
	[ "$q20_blocks" -gt 0 ] && [ "$q20_blocks" -le $(((q20_n - 32) / q20_spb)) ]
}

# --- USB serial shell mode (androidboot.q20.usb=acm, dev flavour): shared by acm-adb and acm-guard --
# Two gadget configurations, both with the vendor ID 0525 of the kernel test initramfs:
#   acm      the CDC ACM port alone: a4a7, bDeviceClass 2. What "on init" of init.classic.dev.rc
#            writes; the root shell is on it before /data is mounted.
#   acm,adb  the same port and adb through FunctionFS: a4ab, bDeviceClass 0 (a composite device
#            names its classes per interface). The kernel shows this list as "acm,ffs".
# Run by hand on a phone on 2026-12-17, after boot had completed: with the second one macOS showed
# the serial port under the same name and "adb devices" listed the phone.
# vendor.q20.usb_gadget says which one is meant: empty or acm, switching (acm-adb is at work) or
# acm,adb. acm-adb sets it before it touches the gadget; acm-guard reads it after the gadget.
# Order with adbd, because of the kernel (drivers/usb/gadget/android.c, patch 0136 in
# kernel/msm8960/patches): adbd may write its descriptors only while adb is in the function list,
# and must have closed its endpoints before a list without adb is written. A kernel without that
# patch dereferences NULL in both cases; one with it refuses the descriptors, and adbd tries again
# every second. So adb goes into the list before adbd starts, and adbd is stopped before it leaves.
Q20_GADGET=/sys/class/android_usb/android0
Q20_GADGET_PROP=vendor.q20.usb_gadget
ACM_ADB_WAIT=15
ACM_STEP=1
ACM_POLL=10
# Status 0 only in a dev image booted with androidboot.q20.usb=acm. acm-adb and acm-guard ask
# before they touch anything: init starts them only under these two conditions and only a dev
# image defines their services (init.classic.dev.rc), and this is a second check of the same, for
# a start that reaches the script another way. Both properties are read-only after boot
# (/vendor/build.prop and the kernel command line).
acm_mode() {
	[ "$(getprop ro.vendor.q20.flavour)" = dev ] && [ "$(getprop ro.boot.q20.usb)" = acm ]
}
gadget_put() { echo "$2" > "$Q20_GADGET/$1"; }
# Disables the gadget and writes the configuration $1 (acm or acm,adb). The caller enables it.
gadget_write() {
	gadget_put enable 0
	gadget_put idVendor 0525
	if [ "$1" = acm,adb ]; then
		gadget_put idProduct a4ab
		gadget_put bDeviceClass 0
	else
		gadget_put idProduct a4a7
		gadget_put bDeviceClass 2
	fi
	gadget_put bDeviceSubClass 0
	gadget_put bDeviceProtocol 0
	gadget_put f_acm/acm_transports tty
	[ "$1" != acm,adb ] || gadget_put f_ffs/aliases adb
	gadget_put functions "$1"
}
# Status 0 when adbd runs and has written its FunctionFS descriptors (usb_ffs.cpp sets
# sys.usb.ffs.ready; init.usb.configfs.rc clears it when adbd stops). With adb in the function
# list and adbd not there, the kernel keeps the whole gadget off the bus, the serial port too.
adbd_ready() {
	[ "$(getprop init.svc.adbd)" = running ] && [ "$(getprop sys.usb.ffs.ready)" = 1 ]
}
# The serial port alone, enabled. adbd is stopped first and given five seconds to go.
gadget_acm_only() {
	if [ "$(getprop init.svc.adbd)" = running ]; then
		setprop ctl.stop adbd
		q20_i=0
		while [ "$q20_i" -lt 5 ] && [ "$(getprop init.svc.adbd)" = running ]; do
			sleep $ACM_STEP
			q20_i=$((q20_i + 1))
		done
	fi
	gadget_write acm
	gadget_put enable 1
	setprop $Q20_GADGET_PROP acm
}

# --- cpu-rate: the CPU clock kept across boots -----------------------------------------------------
# The request and the mark of a try that has not finished (kept in /data/property by init), and what
# the helper publishes for the tuner app, which cannot read the root-only file itself: the clock the
# cores run at, and "ok" (the kernel takes a switch), "locked" (the kernel takes none until the next
# boot) or "none" (no switch in this kernel).
CPU_RATE_PROP=persist.vendor.q20.cpu_mhz
CPU_RATE_MARK=persist.vendor.q20.cpu_mhz_trying
CPU_RATE_NOW=vendor.q20.tuner.cpu_mhz
CPU_RATE_STATE=vendor.q20.tuner.cpu_state
# The clocks the kernel's switch has (board-q20-cpufreq.c): PLL8, HFPLL/2, and the HFPLL every boot
# starts on.
CPU_RATES="384 756 1512"
CPU_RATE_BOOT=1512
CPU_RATE_HOLD=120
CPU_RATE_STEP=2
cpu_say() { echo "q20-cpu-rate: $*" > /dev/kmsg; }
# /proc/q20_cpufreq, which only a kernel with CONFIG_Q20_CPUFREQ_MUX started with q20_cpufreq=on has
# (the test configuration): cpu_state from its "state:" line, cpu_mhz the clock of the online cores
# from their "cpuN: L2CPMR ... -> <MHz> MHz" lines, empty when they differ or a core's secondary
# source is not PLL8. Status 1 without the file or its "state:" line.
cpu_read() {
	cpu_mhz=
	cpu_state=
	cpu_odd=
	[ -r /proc/q20_cpufreq ] || return 1
	while IFS= read -r cpu_l; do
		case $cpu_l in
		"state: switches allowed"*) cpu_state=ok ;;
		"state: "*) cpu_state=locked ;;
		cpu[0-9]": L2CPMR "*"(offline:"*) ;;
		cpu[0-9]": L2CPMR "*"NOT PLL8"*) cpu_odd=1 ;;
		cpu[0-9]": L2CPMR "*" -> "*" MHz"*)
			cpu_r=${cpu_l##*" -> "}
			cpu_r=${cpu_r%% MHz*}
			case $cpu_r in "" | *[!0-9]*) cpu_odd=1 ;; esac
			[ -z "$cpu_mhz" ] || [ "$cpu_mhz" = "$cpu_r" ] || cpu_odd=1
			cpu_mhz=$cpu_r
			;;
		esac
	done < /proc/q20_cpufreq
	[ -n "$cpu_state" ] || return 1
	[ -z "$cpu_odd" ] || cpu_mhz=
	return 0
}
cpu_publish() {
	setprop $CPU_RATE_NOW "$cpu_mhz"
	setprop $CPU_RATE_STATE "$cpu_state"
}
cpu_is_rate() {
	case $1 in
	"" | *[!0-9]*) return 1 ;;
	esac
	case " $CPU_RATES " in
	*" $1 "*) return 0 ;;
	esac
	return 1
}

# --- gpu-rate: the GPU clock rate kept across boots ------------------------------------------------
# The request and the mark of a try that has not finished. Both are kept in /data/property by init.
GPU_RATE_PROP=persist.vendor.q20.gpu_mhz
GPU_RATE_MARK=persist.vendor.q20.gpu_mhz_trying
# The rates a request may name: the rows of the kernel's table (board-q20-gpu.c) above the 128 MHz
# a kernel without q20_gpu_mhz= starts at. Anything else is cleared without a write.
GPU_RATES="192 200 228 266 320 400"
# Seconds the phone has to run at a rate before the mark is cleared, and how often the helper looks.
# The step is also how long a change made during a try waits (the tuner app): 2 s, was 10.
GPU_RATE_HOLD=120
GPU_RATE_STEP=2
gpu_say() { echo "q20-gpu-rate: $*" > /dev/kmsg; }
# The "switch:" line of /proc/q20_gpu, which only a kernel with CONFIG_Q20_GPU_RATE prints (the test
# configuration): gpu_mhz is the rate the clock runs at, gpu_rc the status of the last write.
# gpu_boot is the rate of the boot, q20_gpu_mhz= of the command line, from the "rate:" line when
# that line says the clock was programmed as asked; empty otherwise.
# Status 1 without the "switch:" line.
gpu_read() {
	gpu_sw=
	gpu_mhz=
	gpu_rc=
	gpu_boot=
	[ -r /proc/q20_gpu ] || return 1
	while IFS= read -r gpu_l; do
		case $gpu_l in
		"switch: "*) gpu_sw=${gpu_l%% last: *} ;;
		"rate: q20_gpu_mhz="*"as asked)"*)
			gpu_boot=${gpu_l#rate: q20_gpu_mhz=}
			gpu_boot=${gpu_boot%%,*}
			;;
		esac
	done < /proc/q20_gpu
	gpu_is_row "$gpu_boot" || gpu_boot=
	[ -n "$gpu_sw" ] || return 1
	for gpu_w in $gpu_sw; do
		case $gpu_w in
		hz=*) gpu_mhz=${gpu_w#hz=} ;;
		last_rc=*) gpu_rc=${gpu_w#last_rc=} ;;
		esac
	done
	case $gpu_mhz in
	"" | *[!0-9]*) gpu_mhz= ;;
	*) gpu_mhz=$((gpu_mhz / 1000000)) ;;
	esac
	return 0
}
# The time of kgsl's last snapshot of a GPU that stopped answering (0 before the first): it changes
# when the GPU hangs. Empty when the file cannot be read; a hang is then not noticed here.
gpu_snap() {
	gpu_s=
	[ -r /sys/devices/platform/kgsl-3d0.0/kgsl/kgsl-3d0/snapshot/timestamp ] &&
		read -r gpu_s < /sys/devices/platform/kgsl-3d0.0/kgsl/kgsl-3d0/snapshot/timestamp
	printf '%s' "$gpu_s"
}
# A rate a request may name: one of GPU_RATES.
gpu_is_rate() {
	case $1 in
	"" | *[!0-9]*) return 1 ;;
	esac
	case " $GPU_RATES " in
	*" $1 "*) return 0 ;;
	esac
	return 1
}
# A rate the helper may write back without a try (the rate of the boot, the rate from before a
# try): a row of the kernel's table.
gpu_is_row() {
	[ "$1" = 128 ] || gpu_is_rate "$1"
}
# The request is empty: the clock goes back to the rate of the boot. That rate needs no try, the
# phone booted with it. Nothing is written, and nothing logged, when the clock is there already
# (every boot without a request) or the rate of the boot is not known.
gpu_unset() {
	if [ -z "$gpu_boot" ] || [ -z "$gpu_mhz" ] || [ "$gpu_boot" = "$gpu_mhz" ]; then
		return 0
	fi
	gpu_was=$gpu_mhz
	gpu_wrc=0
	echo "rate $gpu_boot" > /proc/q20_gpu 2>/dev/null || gpu_wrc=$?
	gpu_read
	if [ "$gpu_wrc" = 0 ] && [ "$gpu_mhz" = "$gpu_boot" ]; then
		gpu_say "no request in $GPU_RATE_PROP: back from $gpu_was MHz to the rate of the boot, $gpu_boot MHz"
	else
		gpu_say "no request in $GPU_RATE_PROP, but the kernel did not take the rate of the boot (write status $gpu_wrc, last_rc=${gpu_rc:-unknown}): the clock runs at ${gpu_mhz:-an unknown rate} MHz until the next boot"
	fi
}

# --- success marker for the boot chooser: shared by boot-ok-check and boot-ok ------------------------
# The BB10 side (bb10/boot-chooser in the repository) writes "b2dtry v1 n=<nonce>" to B2DTRY.TXT on
# the card's first partition just before it hands over, and at the next BB10 boot takes
# "b2dok v1 n=<nonce> t=<sha256("<K>:ok:<nonce>")>" in B2DOK.TXT as proof that Android came up. K is
# the marker key, 64 hex digits: state/marker.key on the BB10 side, the file below here (0600 root in
# a 0700 root folder of /data, so it is in no image). marker-key-import puts it there at boot, from
# the last slot of the card's firmware area, which the installer fills on the phone under BB10
# (installer/phone/firmware.sh; bb10/boot-chooser/README.md in the repository, "Card markers").
# The key is never held in a shell variable, passed as an argument or printed: head copies it from
# the file into the pipe that sha256sum reads, and dd and head copy it from the card into the file.
Q20_MARKER_KEY=/data/vendor/q20-marker/marker.key
Q20_CARD_DEV=/dev/block/mmcblk0p1
Q20_CARD_MNT=/mnt/vendor/q20-card
# Status 0 when the key file is a regular file whose first 64 bytes are lowercase hex digits.
marker_key_ok() {
	[ -f "$Q20_MARKER_KEY" ] && [ ! -L "$Q20_MARKER_KEY" ] || return 1
	[ "$(head -c 64 "$Q20_MARKER_KEY" 2>/dev/null | wc -c | tr -d ' ')" = 64 ] || return 1
	[ "$(head -c 64 "$Q20_MARKER_KEY" 2>/dev/null | tr -d '0-9a-f' | wc -c | tr -d ' ')" = 0 ]
}
# Status 0 when the value is 64 lowercase hex digits.
is_hex64() {
	case "$1" in
	'' | *[!0-9a-f]*) return 1 ;;
	esac
	[ "${#1}" = 64 ]
}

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
	dev=$Q20_DATA_DEV
	[ -b "$dev" ] || exit 0
	# Format only when the first 4096 bytes are all zero. partition_wiped() of fs_mgr (libcutils
	# partition_utils.cpp) also counts all-0xff as blank. That case is skipped here and left to the
	# mount_all that follows.
	data_is_blank || exit 0
	# Room for a crypto footer: the block count fs_mgr gives mke2fs for encryptable=footer,
	# (partition size - 16 KiB) / 4096. Only a partition that is blank gets here; a file system
	# that exists is never resized by this script. A footer left from an earlier, encrypted use of
	# the partition is zeroed first: its key opens nothing once the partition is formatted.
	if sectors=$(data_sectors); then
		blocks=$(((sectors - 32) / 8))
		echo "q20-data-prep: $dev is blank, mke2fs -E nodiscard, $blocks blocks of 4 KiB (16 KiB left for a crypto footer)" > /dev/kmsg
		dd if=/dev/zero of="$dev" bs=512 seek=$((sectors - 32)) count=32 conv=notrunc 2>/dev/null ||
			echo "q20-data-prep: could not zero the footer area" > /dev/kmsg
		set -- "$dev" "$blocks"
	else
		echo "q20-data-prep: $dev is blank, mke2fs -E nodiscard over the whole partition (its size is not known: no room for a crypto footer)" > /dev/kmsg
		set -- "$dev"
	fi
	/system/bin/mke2fs -t ext4 -b 4096 -E nodiscard "$@" || {
		echo "q20-data-prep: mke2fs failed" > /dev/kmsg
		exit 1
	}
	/system/bin/e2fsdroid -e -a /data "$dev"
	echo "q20-data-prep: done rc=$?" > /dev/kmsg
	;;
data-fstab)
	# Runs before mount_all in "on late-fs && property:vendor.q20.data=sd" of init.classic.rc and
	# names the fstab it reads in vendor.q20.data_fstab. Reads p4, writes nothing to it.
	#   fstab.classic        /data has encryptable=footer. A file system that mounts gives
	#                        ro.crypto.state=unencrypted and Settings offers "Encrypt phone". One
	#                        that does not mount is taken for an encrypted one: fs_mgr mounts a
	#                        tmpfs on /data and hands over to vold (fs_mgr.cpp fs_mgr_mount_all,
	#                        FS_MGR_MNTALL_DEV_MIGHT_BE_ENCRYPTED).
	#   fstab.classic.plain  no encryption flag: ro.crypto.state=unsupported, and a file system
	#                        that does not mount ends in the tmpfs fallback of data-check.
	# The first is chosen only where encryption exists or can be started: a crypto footer, a blank
	# partition (fs_mgr formats it with room for the footer; data-prep has already formatted it
	# unless androidboot.q20.mkfs=fsmgr), or an ext4 that ends 16 KiB before the end of p4. A file
	# system that fills the partition (every install made before data-prep left the room) and
	# anything unreadable get the second, which is what mount_all read before the flag existed.
	say() { echo "q20-data-fstab: $*" > /dev/kmsg; }
	pick=fstab.classic.plain
	if [ ! -b "$Q20_DATA_DEV" ]; then
		why="no $Q20_DATA_DEV"
	elif data_has_footer; then
		pick=fstab.classic
		why="crypto footer at the end of p4"
	elif data_is_blank; then
		pick=fstab.classic
		why="p4 is blank"
	elif data_has_room; then
		pick=fstab.classic
		why="ext4 ends at least 16 KiB before the end of p4"
	else
		why="no crypto footer and no ext4 that leaves room for one"
	fi
	setprop vendor.q20.data_fstab "$pick"
	say "$pick ($why)"
	;;
data-check)
	# Runs right after mount_all in "on late-fs && property:vendor.q20.data=sd" of init.classic.rc,
	# and again when vold has mounted a decrypted /data (vold.decrypt=trigger_post_fs_data).
	# vendor.q20.data_state:
	#   sd                 card p4 is mounted read-write on /data
	#   sd-encrypted       a dm-crypt device over p4 is mounted read-write on /data
	#   encrypted-pending  p4 holds a crypto footer and /data is not the card yet: vold is to map
	#                      and mount it (default password), is waiting for the password (its
	#                      tmpfs is on /data meanwhile) or is encrypting. Nothing is mounted here
	#   encrypted-no-footer  fs_mgr took a file system that does not mount for an encrypted one
	#                      (ro.crypto.state=encrypted) but p4 has no crypto footer. Nothing is
	#                      mounted here; vold will report the damage
	#   ram-fallback, ram-fallback-trigger  init was asked for the same tmpfs as data=ram (the
	#                      data of that boot is lost at reboot)
	# The tmpfs is not mounted here. This step names the place in vendor.q20.data_ram, and the
	# command after it in the same init action mounts on the place that property names: init may
	# mount on /data, a helper may not (SELinux), and only init's next command comes before
	# post-fs-data fills /data.
	dev=$Q20_DATA_DEV
	say() { echo "q20-data-check: $*" > /dev/kmsg; }
	# A value that is already there is not written again: every write wakes the init action that
	# runs this step a second time, also one that changes nothing.
	state() { [ "$(getprop vendor.q20.data_state)" = "$1" ] || setprop vendor.q20.data_state "$1"; }
	# The fourth field of /proc/mounts holds the options. The line must start with rw there.
	line=$(grep " /data " /proc/mounts | tail -n 1)
	case "$line" in
	"$dev /data ext4 rw"*)
		state sd
		say "/data = $dev ext4 rw"
		exit 0
		;;
	/dev/block/dm-[0-9]*" /data ext4 rw"*)
		state sd-encrypted
		say "/data = ${line%% *} ext4 rw (dm-crypt over $dev)"
		exit 0
		;;
	esac
	# An encrypted /data is never covered with the fallback tmpfs: the data is there, and what is
	# missing is the key or vold's turn.
	if data_has_footer; then
		state encrypted-pending
		say "$dev holds a crypto footer and /data is '${line:-not mounted}': left to vold, no fallback (ro.crypto.state=$(getprop ro.crypto.state))"
		exit 0
	fi
	if [ "$(getprop ro.crypto.state)" = encrypted ]; then
		state encrypted-no-footer
		say "$dev did not mount and has no crypto footer, but init has set ro.crypto.state=encrypted: no fallback is possible in this boot"
		exit 1
	fi
	say "/data is not the card ($dev) read-write: '${line:-not mounted}'. falling back to tmpfs; this boot's data is lost at reboot"
	setprop vendor.q20.data_ram /data
	[ "$(getprop vendor.q20.data_ram)" = /data ] || {
		say "could not ask init for the tmpfs (vendor.q20.data_ram)"
		exit 1
	}
	if [ -n "$(getprop ro.crypto.state)" ]; then
		# init has already raised nonencrypted (for example the device is absent, so mount_all
		# skipped it and ended in success).
		state ram-fallback
	else
		# mount_all failed, so init raised neither ro.crypto.state nor nonencrypted. Satisfy the
		# condition of zygote-start; the property action of init.classic.rc then raises
		# nonencrypted (class_start main and late_start).
		setprop ro.crypto.state unsupported
		state ram-fallback-trigger
	fi
	say "fallback asked of init (vendor.q20.data_ram=/data): data_state=$(getprop vendor.q20.data_state) ro.crypto.state=$(getprop ro.crypto.state)"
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
acm-adb)
	# adb beside the serial shell. The gadget is off the bus from the first write until adbd is
	# ready (three seconds when this was done by hand), so the terminal on the serial port gets a
	# fresh shell afterwards: init starts vendor.q20-acm-shell again when the port hangs up.
	# service.adb.root=1 is what "adb root" sets once LineageOS's switch allows it: adbd then keeps
	# root in a debuggable build (packages/modules/adb/daemon/main.cpp, should_drop_privileges).
	# The switch itself ("Rooted debugging", the adb_root service) is left as it is: that service
	# reads /data/adbroot/enabled only when it starts and takes a change only from the system UID.
	# Security weakening (dev flavour, androidboot.q20.usb=acm): adb without authentication (the
	# debug ramdisk's ro.adb.secure=0), as root, beside the unauthenticated root shell.
	if ! acm_mode; then
		echo "q20-acm-adb: not a dev image booted with androidboot.q20.usb=acm, nothing done" > /dev/kmsg
		exit 1
	fi
	setprop $Q20_GADGET_PROP switching
	setprop service.adb.root 1
	gadget_write acm,adb
	setprop ctl.start adbd
	n=0
	while [ "$n" -lt "$ACM_ADB_WAIT" ] && ! adbd_ready; do
		sleep $ACM_STEP
		n=$((n + 1))
	done
	if adbd_ready; then
		gadget_put enable 1
		setprop $Q20_GADGET_PROP acm,adb
		echo "q20-acm-adb: adbd ready after $n s, gadget is acm,adb (0525:a4ab)" > /dev/kmsg
	else
		echo "q20-acm-adb: adbd not ready after $ACM_ADB_WAIT s, back to acm alone" > /dev/kmsg
		gadget_acm_only
	fi
	;;
acm-guard)
	# Writes again the configuration that is meant (see "USB serial shell mode" above): the values
	# of "on init && property:ro.boot.q20.usb=acm" in init.classic.dev.rc, or acm,adb once acm-adb
	# has switched. sys.usb.configfs=2 puts the AOSP gadget rules to sleep, so no known path
	# changes the configuration; this is insurance against losing the shell to an unknown one,
	# and to adbd going away under acm,adb (the kernel then takes the serial port off the bus
	# too). Every restore makes USB enumerate again, so the count is capped at five.
	#   meant     gadget                      adbd        does
	#   acm       acm, enabled                any         nothing
	#   acm       anything else               any         restores acm (stops adbd first)
	#   acm,adb   acm,ffs, enabled            ready       nothing
	#   acm,adb   anything else               ready       restores acm,adb
	#   acm,adb   acm,ffs, enabled            not ready   waits one poll (adbd restarts after
	#                                                     "adb unroot" or a crash), then acm
	#   acm,adb   anything else               not ready   restores acm
	#   switching any                         any         waits three polls, then restores acm
	# A fall back to acm is kept for the rest of the boot: nothing switches to acm,adb again.
	if ! acm_mode; then
		echo "q20-acm-guard: not a dev image booted with androidboot.q20.usb=acm, nothing done" > /dev/kmsg
		exit 1
	fi
	n=0
	w=0
	while [ "$n" -lt 5 ]; do
		sleep $ACM_POLL
		f=$(cat $Q20_GADGET/functions 2>/dev/null)
		e=$(cat $Q20_GADGET/enable 2>/dev/null)
		# Leave it alone when the read failed (empty value).
		[ -n "$f" ] && [ -n "$e" ] || continue
		m=$(getprop $Q20_GADGET_PROP)
		want=acm
		case "$m" in
		switching)
			w=$((w + 1))
			[ "$w" -gt 3 ] || continue
			;;
		acm,adb)
			if adbd_ready; then
				if [ "$f" = acm,ffs ] && [ "$e" = 1 ]; then
					w=0
					continue
				fi
				want=acm,adb
			elif [ "$f" = acm,ffs ] && [ "$e" = 1 ] && [ "$w" -lt 1 ]; then
				w=1
				continue
			fi
			;;
		*)
			[ "$f" = acm ] && [ "$e" = 1 ] && continue
			;;
		esac
		w=0
		n=$((n + 1))
		echo "q20-acm-guard: gadget functions='$f' enable=$e, meant '${m:-acm}', restoring $want ($n/5)" > /dev/kmsg
		if [ "$want" = acm,adb ]; then
			gadget_write acm,adb
			gadget_put enable 1
		else
			gadget_acm_only
		fi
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
		# With data=ram, on a data=sd boot that fell back to tmpfs (data-check), or while an
		# encrypted /data waits for its password (vold's tmpfs), /data does not persist, so the
		# address is derived from the card's CID.
		persists=0
		case "$(getprop vendor.q20.data_state)" in
		sd | sd-encrypted) [ "$(getprop vendor.q20.data)" = ram ] || persists=1 ;;
		esac
		if [ "$persists" = 0 ] && [ -r /sys/block/mmcblk0/device/cid ]; then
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
	# (installer/phone/firmware.sh describes the format). Here each file named there is checked against $pins of the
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
	# Runs once per boot and retries nothing. Result per slot: vendor.q20.firmware.<slot> = ok, absent or differs,
	# and one kernel log line.
	disk=/dev/block/mmcblk0
	pins=/vendor/etc/q20-firmware.txt
	dst=/mnt/vendor/q20-firmware
	par=/sys/module/bcmdhd/parameters
	say() { echo "q20-firmware: $*" > /dev/kmsg; }
	[ -d "$dst" ] || { say "no $dst"; exit 1; }
	[ -f "$pins" ] || { say "no $pins"; exit 1; }
	area=$dst/.area
	part=$dst/.part
	rm -f "$area" "$part"
	umask 022
	# The copy of the area is for root alone while it exists: its last slot is the boot chooser's marker key
	# (marker-key-import), which this step does not take.
	# (The first line is compared by grep, not in a command substitution: a blank area is zero bytes.)
	if ! (umask 077; dd if="$disk" of="$area" bs=1048576 skip=1 count=3 2>/dev/null) ||
	   ! head -c 4096 "$area" 2>/dev/null | head -n 1 | grep -q -a -x -F "bb2droid-firmware-area 1"; then
		say "no firmware area on the card"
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
	rm -f "$area"
	for f in "$dst"/*; do [ -f "$f" ] && chmod 0444 "$f"; done
	[ -e "$par/firmware_path" ] && echo "$dst/bcmdhd_sta.bin" > "$par/firmware_path"
	[ -e "$par/nvram_path" ] && echo "$dst/nvram_net.txt" > "$par/nvram_path"
	exit 0
	;;
marker-key-import)
	# The boot chooser's marker key, from the card's firmware area into $Q20_MARKER_KEY. The installer has
	# the phone copy the key into the last slot of that area (installer/phone/firmware.sh): the header line
	# "marker-key <offset> 65 <sha256>" and, at that offset, the key's 64 hex digits and a line end. The
	# area is outside every partition, so the key is still there after Android's data was reset or
	# formatted, and this step puts it back.
	# Runs in post-fs-data (init.classic.rc), after init has made the key's folder, and again when vold
	# has mounted a decrypted /data. It writes only when /data is the card's partition, read-write: not
	# into the tmpfs of the fallback and not into vold's tmpfs while an encrypted /data is not open. A
	# key file that already holds the slot's bytes is left alone, so a normal boot writes nothing.
	# What is taken is checked: the header's first line, an offset that is a multiple of 4096 inside the
	# area, the size 65, the SHA-256 of the header line over the 65 bytes, 64 lowercase hex digits, a line
	# end. The check is against damage and other formats: who can write the area can also give it a key
	# of their own with its hash (docs/security.md).
	# The key goes from dd through head into the file and from the file into sha256sum, tr and wc: it is
	# in no shell variable, no argument and no log line. Of the header only the offset and the hash are
	# held. Result: vendor.q20.marker_key and one kernel log line.
	#   placed    the key file was written (new, or it held something else)
	#   kept      the key file already holds the key of the area
	#   no-data   /data is not the card's partition read-write in this boot
	#   no-area   the card has no firmware area
	#   no-slot   the area has no marker key: it was written by an installer from before the slot
	#             existed, or the phone had no key. "bb2droid install" again adds it
	#   bad-slot  the slot's line or bytes are not as described above
	#   failed    the key's folder is missing or the file could not be written
	disk=/dev/block/mmcblk0
	new=$Q20_MARKER_KEY.new
	say() { echo "q20-marker-key: $*" > /dev/kmsg; }
	state() { setprop vendor.q20.marker_key "$1"; }
	# the first 4096 bytes of the area (it starts at MiB 1 of the card)
	header() { dd if="$disk" bs=4096 skip=256 count=1 2>/dev/null; }
	# Status 0 when the file is the key's 64 lowercase hex digits and a line end, with that SHA-256.
	slot_ok() {
		[ -f "$1" ] && [ ! -L "$1" ] || return 1
		[ "$(head -c 66 "$1" 2>/dev/null | wc -c | tr -d ' ')" = 65 ] || return 1
		[ "$(head -c 64 "$1" 2>/dev/null | tr -d '0-9a-f' | wc -c | tr -d ' ')" = 0 ] || return 1
		[ "$(head -c 65 "$1" 2>/dev/null | wc -l | tr -d ' ')" = 1 ] || return 1
		[ "$(head -c 65 "$1" 2>/dev/null | sha256sum | cut -c1-64)" = "$2" ]
	}
	umask 077
	line=$(grep " /data " /proc/mounts | tail -n 1)
	case "$line" in
	"$Q20_DATA_DEV /data ext4 rw"* | /dev/block/dm-[0-9]*" /data ext4 rw"*) ;;
	*)
		state no-data
		say "/data is not the card's partition read-write: the marker key is not put there in this boot"
		exit 0
		;;
	esac
	[ -d "${Q20_MARKER_KEY%/*}" ] && [ ! -L "${Q20_MARKER_KEY%/*}" ] || { state failed; say "no folder for the marker key in /data"; exit 0; }
	rm -f "$new"
	# (Lines are matched by grep, not held whole in a command substitution: a blank area is zero bytes.)
	if ! header | head -n 1 | grep -q -a -x -F "bb2droid-firmware-area 1"; then
		state no-area
		say "no firmware area on the card: no marker key to take"
		exit 0
	fi
	line=$(header | grep -a -E '^marker-key [1-9][0-9]{3,6} 65 [0-9a-f]{64}$' | head -n 1)
	if [ -z "$line" ]; then
		if header | grep -q -a '^marker-key '; then
			state bad-slot
			say "the marker key's line in the card's firmware area is not in the known format: nothing taken"
		else
			state no-slot
			say "the card's firmware area holds no marker key (run the installer again to add it): no success marker will be written"
		fi
		exit 0
	fi
	set -- $line
	if [ $(($2 % 4096)) != 0 ] || [ $(($2 + $3)) -gt 3145728 ]; then
		state bad-slot
		say "the marker key's place in the card's firmware area is not valid: nothing taken"
		exit 0
	fi
	if slot_ok "$Q20_MARKER_KEY" "$4"; then
		state kept
		say "the marker key in /data is the one of the card's firmware area"
		exit 0
	fi
	if ! { dd if="$disk" bs=4096 skip=$((256 + $2 / 4096)) count=1 2>/dev/null | head -c 65 > "$new"; } 2>/dev/null ||
	   ! slot_ok "$new" "$4"; then
		rm -f "$new"
		state bad-slot
		say "the marker key in the card's firmware area does not have its recorded hash or is not 64 hex digits: nothing taken"
		exit 0
	fi
	if ! chmod 0600 "$new" || ! mv -f "$new" "$Q20_MARKER_KEY"; then
		rm -f "$new"
		state failed
		say "could not write the marker key to /data"
		exit 0
	fi
	sync
	state placed
	say "the marker key of the card's firmware area was put into /data"
	;;
boot-ok-check)
	# Runs once sys.boot_completed=1 (init.classic.rc). Mounts and writes nothing. Its result,
	# vendor.q20.boot_ok:
	#   no-key   no usable marker key in /data: marker-key-import found none in the card's firmware
	#            area (vendor.q20.marker_key says why), or /data is not the card's (tmpfs
	#            fallback, an encrypted /data that is not open)
	#   no-card  Android does not run from the card (the vendor image is not mmcblk0p3), so
	#            mmcblk0p1 is not known to be the partition the boot chooser reads
	#   mount    init mounts mmcblk0p1 and runs boot-ok
	say() { echo "q20-boot-ok: $*" > /dev/kmsg; }
	if ! marker_key_ok; then
		setprop vendor.q20.boot_ok no-key
		say "no usable marker key in /data: no success marker is written (the boot chooser counts this start as unconfirmed)"
		exit 0
	fi
	if ! grep -q "^/dev/block/mmcblk0p3 /vendor " /proc/mounts; then
		setprop vendor.q20.boot_ok no-card
		say "/vendor is not /dev/block/mmcblk0p3: the card's first partition is left alone"
		exit 0
	fi
	setprop vendor.q20.boot_ok mount
	;;
boot-ok)
	# Runs between init's mount and umount of the card's first partition (the FAT that BB10 reads)
	# on $Q20_CARD_MNT. The only thing written there is B2DOK.TXT (an older one is replaced);
	# nothing else is created, changed or deleted, and no block device is opened. A missing or
	# read-only mount, no attempt marker, or one that is not in the boot chooser's format: nothing
	# is written. vendor.q20.boot_ok:
	#   not-mounted, read-only  the partition is not mounted there, or not read-write (the kernel
	#                           command line lacks q20_sd=rw, or the mount failed)
	#   no-attempt              no B2DTRY.TXT: not started by an armed boot chooser, or its write
	#                           to the card failed. Nothing to answer
	#   bad-attempt             B2DTRY.TXT is not "b2dtry v1 n=<64 hex digits>"
	#   failed                  the token could not be computed or the file could not be written
	#   written                 B2DOK.TXT holds the answer to this attempt
	# Neither the key nor the token is logged; of the nonce (which BB10 apps can read on the card
	# anyway) the first eight digits are.
	say() { echo "q20-boot-ok: $*" > /dev/kmsg; }
	state() { setprop vendor.q20.boot_ok "$1"; }
	mnt=$Q20_CARD_MNT
	marker_key_ok || { state no-key; say "no usable marker key in /data"; exit 0; }
	# device, mount point, type, options: the options must start with rw
	line=$(grep "^$Q20_CARD_DEV $mnt " /proc/mounts | tail -n 1)
	[ -n "$line" ] || { state not-mounted; say "$Q20_CARD_DEV is not mounted on $mnt: nothing written"; exit 0; }
	set -- $line
	case "$4" in
	rw | rw,*) ;;
	*) state read-only; say "$Q20_CARD_DEV is mounted read-only: nothing written"; exit 0 ;;
	esac
	# The boot chooser reads both spellings of a name; so does this.
	try=
	for f in "$mnt/B2DTRY.TXT" "$mnt/b2dtry.txt"; do
		if [ -f "$f" ] && [ ! -L "$f" ]; then try=$f; break; fi
	done
	[ -n "$try" ] || { state no-attempt; say "no B2DTRY.TXT on the card: nothing to answer"; exit 0; }
	first=$(head -c 256 "$try" 2>/dev/null | head -n 1)
	nonce=${first#"b2dtry v1 n="}
	if [ "$first" = "$nonce" ] || ! is_hex64 "$nonce"; then
		state bad-attempt
		say "B2DTRY.TXT is not a b2dtry v1 line with a nonce of 64 hex digits: nothing written"
		exit 0
	fi
	token=$({ head -c 64 "$Q20_MARKER_KEY"; echo ":ok:$nonce"; } 2>/dev/null | tr -d '\n' | sha256sum | cut -c1-64)
	is_hex64 "$token" || { state failed; say "could not compute the token: nothing written"; exit 0; }
	answer="b2dok v1 n=$nonce t=$token"
	for f in "$mnt/B2DOK.TXT" "$mnt/b2dok.txt"; do
		if [ -e "$f" ] || [ -L "$f" ]; then rm -f "$f"; fi
	done
	# (the braces: a redirection that fails would otherwise put the shell's own message on standard error)
	if ! { echo "$answer" > "$mnt/B2DOK.TXT"; } 2>/dev/null || [ "$(head -n 1 "$mnt/B2DOK.TXT" 2>/dev/null)" != "$answer" ]; then
		rm -f "$mnt/B2DOK.TXT"
		sync
		state failed
		say "could not write B2DOK.TXT"
		exit 0
	fi
	sync
	state written
	say "wrote B2DOK.TXT for the attempt $(echo "$nonce" | cut -c1-8)..."
	;;
cpu-rate)
	# Started by init.classic.rc in the dev flavour once sys.boot_completed is 1, and again when
	# persist.vendor.q20.cpu_mhz changes after that. Every start publishes the clock the cores run
	# at and the state of the kernel's switch (cpu_publish), for the tuner app.
	#
	# The kernel's switch (board-q20-cpufreq.c, q20_cpufreq=on) moves every online core to 384, 756
	# or 1512 MHz with the core's clock multiplexer alone; the voltage stays where BB10 left it. No
	# cpufreq driver is registered, so there is no governor and no minimum or maximum to set. Every
	# boot starts at 1512 MHz. Unset or empty: 1512 MHz, written at once when the cores run at
	# another clock (it is the clock of the boot and needs no try).
	#
	# A try of another clock is guarded like a GPU rate (gpu-rate below): the mark
	# persist.vendor.q20.cpu_mhz_trying is set and read back before the write and cleared only after
	# CPU_RATE_HOLD seconds; a helper that finds the mark at its start clears the request and the
	# mark and writes nothing. The request is also cleared when the kernel does not take the clock.
	# A kernel without the switch: "none" is published, one line when there is a request, nothing
	# written.
	want=$(getprop $CPU_RATE_PROP)
	mark=$(getprop $CPU_RATE_MARK)
	if ! cpu_read; then
		cpu_mhz=
		cpu_state=none
		cpu_publish
		[ -z "$want" ] || cpu_say "no /proc/q20_cpufreq (not the test kernel, or no q20_cpufreq=on): $CPU_RATE_PROP=$want not applied"
		exit 0
	fi
	cpu_publish
	if [ -n "$mark" ]; then
		setprop $CPU_RATE_PROP ""
		setprop $CPU_RATE_MARK ""
		cpu_say "the try of $mark MHz did not finish (the phone hung or restarted within $CPU_RATE_HOLD s of it): $CPU_RATE_PROP cleared, the cores stay at the clock of the boot"
		exit 0
	fi
	while :; do
		want=$(getprop $CPU_RATE_PROP)
		if [ -n "$want" ] && ! cpu_is_rate "$want"; then
			setprop $CPU_RATE_PROP ""
			cpu_say "$CPU_RATE_PROP is not one of $CPU_RATES: cleared, nothing written"
			exit 0
		fi
		if [ "$cpu_mhz" = "${want:-$CPU_RATE_BOOT}" ]; then
			[ -z "$want" ] || cpu_say "the cores already run at $want MHz: nothing written"
			exit 0
		fi
		before=$cpu_mhz
		if [ -z "$want" ]; then
			# back to the clock of the boot: no mark, no hold time. Not when the cores' clock
			# could not be read as one figure: nothing is known that a write would correct.
			[ -n "$cpu_mhz" ] || exit 0
			wrc=0
			echo "$CPU_RATE_BOOT" > /proc/q20_cpufreq 2>/dev/null || wrc=$?
			cpu_read
			cpu_publish
			if [ "$wrc" = 0 ] && [ "$cpu_mhz" = "$CPU_RATE_BOOT" ]; then
				cpu_say "no request in $CPU_RATE_PROP: back from $before MHz to the clock of the boot, $CPU_RATE_BOOT MHz"
			else
				cpu_say "no request in $CPU_RATE_PROP, but the kernel did not take $CPU_RATE_BOOT MHz (write status $wrc, switch state ${cpu_state:-unknown}): the cores run at ${cpu_mhz:-an unknown clock} MHz until the next boot"
			fi
			exit 0
		fi
		setprop $CPU_RATE_MARK "$want"
		if [ "$(getprop $CPU_RATE_MARK)" != "$want" ]; then
			cpu_say "cannot record the try in $CPU_RATE_MARK: $want MHz not written"
			exit 0
		fi
		wrc=0
		echo "$want" > /proc/q20_cpufreq 2>/dev/null || wrc=$?
		cpu_read
		cpu_publish
		if [ "$wrc" != 0 ] || [ "$cpu_mhz" != "$want" ]; then
			setprop $CPU_RATE_PROP ""
			setprop $CPU_RATE_MARK ""
			cpu_say "the kernel did not take $want MHz (write status $wrc, switch state ${cpu_state:-unknown}, the cores run at ${cpu_mhz:-an unknown clock} MHz): $CPU_RATE_PROP cleared"
			exit 0
		fi
		cpu_say "trying $want MHz (was ${before:-unknown} MHz): kept when the phone runs $CPU_RATE_HOLD s at it"
		left=$CPU_RATE_HOLD
		now=$want
		while [ "$left" -gt 0 ]; do
			sleep $CPU_RATE_STEP
			left=$((left - CPU_RATE_STEP))
			now=$(getprop $CPU_RATE_PROP)
			[ "$now" = "$want" ] || break
		done
		cpu_read
		cpu_publish
		setprop $CPU_RATE_MARK ""
		if [ "$now" != "$want" ]; then
			# The request changed during the hold time: this try ends without a verdict and the
			# new value is looked at from the start.
			cpu_say "$CPU_RATE_PROP changed during the try of $want MHz"
			continue
		fi
		if [ "$cpu_mhz" = "$want" ]; then
			cpu_say "$want MHz ran $CPU_RATE_HOLD s: kept, and written again at the next boot"
		else
			cpu_say "the cores run at ${cpu_mhz:-an unknown clock} MHz after $CPU_RATE_HOLD s, not the $want MHz written (another writer): not confirmed, $CPU_RATE_PROP stays"
		fi
		exit 0
	done
	;;
gpu-rate)
	# Started by init.classic.rc in the dev flavour once sys.boot_completed is 1, and again when
	# persist.vendor.q20.gpu_mhz changes after that. Unset or empty: the rate of the boot stays
	# (q20_gpu_mhz= of the command line) and nothing is written.
	#
	# A rate that hangs the phone must not be written again at the next boot, so a try is recorded
	# before the write and the record is cleared only when the try ends:
	#   1. persist.vendor.q20.gpu_mhz_trying=<rate> is set and read back. init returns from the
	#      set once the value is in /data/property.
	#   2. "rate <rate>" goes to /proc/q20_gpu; the kernel's "switch:" line must then show the
	#      clock at that rate.
	#   3. For GPU_RATE_HOLD seconds the helper looks every GPU_RATE_STEP seconds. Then the clock
	#      must still run at the rate and kgsl must have taken no snapshot of a hung GPU.
	#   4. Only then the mark is cleared. The request stays and is tried again at the next boot.
	# A helper that starts and finds the mark knows that the try before it did not get to step 4:
	# the phone hung, was restarted or was switched off during the hold time. It clears the request
	# and the mark and writes nothing. A restart on purpose within the hold time therefore drops
	# the request as well; set it again.
	# The request is also cleared when the kernel does not take the rate and when the GPU hung
	# during the hold time (the clock then goes back to the rate from before the try).
	# A kernel without the switch (the release configuration): one line, nothing set, nothing written.
	# A request that is taken back (set to empty, as the tuner app's "rate of the boot" does) puts
	# the clock back on the rate of the boot at once (gpu_unset).
	want=$(getprop $GPU_RATE_PROP)
	mark=$(getprop $GPU_RATE_MARK)
	if [ -z "$want" ] && [ -z "$mark" ]; then
		gpu_read && gpu_unset
		exit 0
	fi
	if [ -n "$mark" ]; then
		setprop $GPU_RATE_PROP ""
		setprop $GPU_RATE_MARK ""
		gpu_say "the try of $mark MHz did not finish (the phone hung or restarted within $GPU_RATE_HOLD s of it): $GPU_RATE_PROP cleared, the clock stays at the rate of the boot"
		exit 0
	fi
	if ! gpu_read; then
		gpu_say "no rate switch in /proc/q20_gpu (not the test kernel): $GPU_RATE_PROP=$want not applied"
		exit 0
	fi
	while :; do
		want=$(getprop $GPU_RATE_PROP)
		if [ -z "$want" ]; then
			gpu_unset
			exit 0
		fi
		if ! gpu_is_rate "$want"; then
			setprop $GPU_RATE_PROP ""
			gpu_say "$GPU_RATE_PROP is not one of $GPU_RATES: cleared, nothing written"
			exit 0
		fi
		if [ "$gpu_mhz" = "$want" ]; then
			gpu_say "the clock already runs at $want MHz: nothing written"
			exit 0
		fi
		before=$gpu_mhz
		snap=$(gpu_snap)
		setprop $GPU_RATE_MARK "$want"
		if [ "$(getprop $GPU_RATE_MARK)" != "$want" ]; then
			gpu_say "cannot record the try in $GPU_RATE_MARK: $want MHz not written"
			exit 0
		fi
		wrc=0
		echo "rate $want" > /proc/q20_gpu 2>/dev/null || wrc=$?
		gpu_read
		if [ "$wrc" != 0 ] || [ "$gpu_mhz" != "$want" ]; then
			setprop $GPU_RATE_PROP ""
			setprop $GPU_RATE_MARK ""
			gpu_say "the kernel did not take $want MHz (write status $wrc, last_rc=${gpu_rc:-unknown}, the clock runs at ${gpu_mhz:-an unknown rate} MHz): $GPU_RATE_PROP cleared"
			exit 0
		fi
		gpu_say "trying $want MHz (was ${before:-unknown} MHz): kept when the phone runs $GPU_RATE_HOLD s at it"
		left=$GPU_RATE_HOLD
		now=$want
		while [ "$left" -gt 0 ]; do
			sleep $GPU_RATE_STEP
			left=$((left - GPU_RATE_STEP))
			now=$(getprop $GPU_RATE_PROP)
			[ "$now" = "$want" ] || break
			[ "$(gpu_snap)" = "$snap" ] || break
		done
		gpu_read
		if [ "$(gpu_snap)" != "$snap" ]; then
			back=failed
			if gpu_is_row "$before"; then
				echo "rate $before" > /proc/q20_gpu 2>/dev/null && back=written
			fi
			setprop $GPU_RATE_PROP ""
			setprop $GPU_RATE_MARK ""
			gpu_say "the GPU hung at $want MHz (kgsl took a snapshot): $GPU_RATE_PROP cleared, the rate from before, ${before:-unknown} MHz, $back"
			exit 0
		fi
		setprop $GPU_RATE_MARK ""
		if [ "$now" != "$want" ]; then
			# The request changed during the hold time: this try ends without a verdict and the
			# new value is looked at from the start.
			gpu_say "$GPU_RATE_PROP changed during the try of $want MHz"
			continue
		fi
		if [ "$gpu_mhz" = "$want" ]; then
			gpu_say "$want MHz ran $GPU_RATE_HOLD s: kept, and written again at the next boot"
		else
			gpu_say "the clock runs at ${gpu_mhz:-an unknown rate} MHz after $GPU_RATE_HOLD s, not the $want MHz written (another writer): not confirmed, $GPU_RATE_PROP stays"
		fi
		exit 0
	done
	;;
*)
	echo "usage: q20-boot.sh stayon|stayon-off|suw-skip|wdt-guard|data-prep|data-fstab|data-check|acm-adb|acm-guard|wifi-mac|firmware-import|marker-key-import|boot-ok-check|boot-ok|gsf-id|cpu-rate|gpu-rate" >&2
	exit 64
	;;
esac
