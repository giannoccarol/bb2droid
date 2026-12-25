# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
# shellcheck shell=sh
#
# Boot timeline: from the start of the kernel to the launcher, read after the boot from what the
# phone recorded anyway. Run it within a few minutes of the boot: the kernel log ring is 512 KiB
# and the event log is a ring as well.
#
# Sources (all times are seconds since the kernel started):
#   ro.boottime.* properties  init's own record: when each service started (ns), how long first
#                             stage, SELinux set-up, the cold boot wait and each mount_all took (ms)
#   kernel log                end of the kernel's start-up, init's stages and triggers, slow init
#                             commands, the exec steps of init.classic.rc (data-prep, wifi-mac)
#   event log                 boot_progress_* (their value is the uptime in ms), boot animation end
#   main and system log       the "took to complete" lines of zygote and system_server, and
#                             "Displayed" lines of the first activities (the launcher)
# Settings: PERF_MIN_MS (default 200) = shortest "took to complete" step that is printed.

PERF_MIN_MS=${PERF_MIN_MS:-200}

perf_env boot
emit boot now="$(up)"

getprop 2>/dev/null </dev/null | sed -n 's/^\[ro\.boottime\.\([^]]*\)\]: \[\([0-9]*\)\]$/\1 \2/p' |
while read -r b_name b_value; do
	emit boottime name="$(sp "$b_name")" value="$b_value"
done

# Kernel log: one record per marker, the first occurrence only.
b_seen=" "
b_first=
dmesg 2>/dev/null </dev/null > "$PERF_TMP/dmesg" || : > "$PERF_TMP/dmesg"
while IFS= read -r b_line; do
	case $b_line in "["*"]"*) ;; *) continue ;; esac
	b_t=${b_line#\[}; b_t=${b_t%%\]*}
	# shellcheck disable=SC2086
	set -- $b_t
	b_t=$1
	[ -n "$b_first" ] || { b_first=$b_t; emit dmesg first_t="$b_t"; }
	b_ev=
	case $b_line in
	*"Linux version "*) b_ev=kernel_start ;;
	*"Freeing init memory"*) b_ev=kernel_done ;;
	*"init first stage started"*) b_ev=init_first_stage ;;
	*"Loading SELinux policy"*) b_ev=selinux_load ;;
	*"init second stage started"*) b_ev=init_second_stage ;;
	*"processing action (early-init)"*) b_ev=early_init ;;
	*"processing action (init)"*) b_ev=init ;;
	*"processing action (late-init)"*) b_ev=late_init ;;
	*"processing action (fs)"*) b_ev=fs ;;
	*"processing action (post-fs)"*) b_ev=post_fs ;;
	*"processing action (late-fs"*) b_ev=late_fs ;;
	*"processing action (post-fs-data)"*) b_ev=post_fs_data ;;
	*"processing action (zygote-start"*) b_ev=zygote_start ;;
	*"processing action (nonencrypted)"*) b_ev=nonencrypted ;;
	*"processing action (early-boot)"*) b_ev=early_boot ;;
	*"processing action (boot)"*) b_ev=boot ;;
	*"processing action (sys.boot_completed=1"*) b_ev=boot_completed ;;
	*"q20-data-prep:"*"blank"*) b_ev=data_prep_start ;;
	*"q20-data-prep: done"*) b_ev=data_prep_done ;;
	*"q20-data-check:"*) b_ev=data_check ;;
	*"init: Command '"*" took "*"ms"*)
		b_x=$(printf '%s\n' "$b_line" | sed -n "s/.*init: Command '\([^']*\)' action=\([^ ]*\) .* took \([0-9]*\)ms.*/\3 \2 \1/p")
		if [ -n "$b_x" ]; then
			# shellcheck disable=SC2086
			set -- $b_x
			b_ms=$1 b_act=$2
			shift 2
			emit slowcmd t="$b_t" ms="$b_ms" action="$(sp "$b_act")" cmd="$(sp "$*")"
		fi
		continue
		;;
	*"Service '"*" waiting took "*)
		# 'exec <number> (<command>)', or the name of the service init waited for
		b_x=$(printf '%s\n' "$b_line" | sed -n \
			-e "s/.*Service 'exec [0-9]* (\([^)]*\))'.* waiting took \([0-9.]*\) seconds.*/\2 \1/p" \
			-e "s/.*Service '\([A-Za-z0-9._-]*\)' .* waiting took \([0-9.]*\) seconds.*/\2 \1/p")
		if [ -n "$b_x" ]; then
			# shellcheck disable=SC2086
			set -- $b_x
			b_s=$1
			shift
			emit execwait t="$b_t" s="$b_s" cmd="$(sp "$*")"
		fi
		continue
		;;
	esac
	[ -n "$b_ev" ] || continue
	case $b_seen in *" $b_ev "*) continue ;; esac
	b_seen="$b_seen$b_ev "
	emit mark t="$b_t" ev="$b_ev"
done < "$PERF_TMP/dmesg"
rm -f "$PERF_TMP/dmesg"

# Event log.
logcat -d -b events -v monotonic 2>/dev/null </dev/null |
grep -E ' (boot_progress_[a-z_]+|sf_stop_bootanim|wm_boot_animation_done): ' |
while read -r e_t e_pid e_tid e_lvl e_tag e_val e_rest; do
	emit event t="$(sp "$e_t")" tag="$(sp "${e_tag%:}")" value="$(sp "${e_val#\[}")"
done

# Steps of zygote and system_server that took long, and the first activities shown.
logcat -d -b main,system -v monotonic 2>/dev/null </dev/null > "$PERF_TMP/logcat"
sed -n 's/^ *\([0-9][0-9.]*\) .* \([A-Za-z0-9]*Timing\) *: \(.*\) took to complete: \([0-9][0-9]*\)ms.*/\1 \2 \4 \3/p' "$PERF_TMP/logcat" |
while read -r tm_t tm_tag tm_ms tm_name; do
	[ "$tm_ms" -ge "$PERF_MIN_MS" ] || continue
	emit timing t="$tm_t" tag="$(sp "$tm_tag")" ms="$tm_ms" name="$(sp "$tm_name")"
done
sed -n 's/^ *\([0-9][0-9.]*\) .* Displayed \([^ :]*\): +\([0-9a-z]*\).*/\1 \2 \3/p' "$PERF_TMP/logcat" | head -n 8 |
while read -r d_t d_comp d_delay; do
	emit displayed t="$d_t" component="$(compname "$d_comp")" delay="$(sp "$d_delay")"
done
rm -f "$PERF_TMP/logcat"

h=$(component home)
emit home component="$(compname "$h")"
