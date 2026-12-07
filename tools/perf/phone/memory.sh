# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
# shellcheck shell=sh
#
# Memory: the state before and after a scripted app-switch sequence, and what was killed in
# between. An app that comes back with LaunchState COLD after the first round had been killed:
# that is the reload a user sees.
# Settings:
#   PERF_MEM_MODE  switch (default) or snapshot (the state only, no app is started)
#   PERF_APPS      packages to cycle through (default: the stock apps below that are installed;
#                  add the heavy apps you use to see real pressure)
#   PERF_ROUNDS    rounds through the list (default 3)
#   PERF_SETTLE    seconds between two apps (default 3)
#   PERF_DUMPSYS   1 = also "dumpsys meminfo -c" before and after (default 1; it takes a while and
#                  allocates memory itself)

PERF_MEM_MODE=${PERF_MEM_MODE:-switch}
PERF_APPS=${PERF_APPS:-com.android.settings org.lineageos.jelly org.lineageos.etar com.android.contacts com.android.dialer com.android.calculator2 com.android.deskclock com.android.documentsui org.lineageos.recorder org.lineageos.aperture org.lineageos.glimpse com.android.messaging}
PERF_ROUNDS=${PERF_ROUNDS:-3}
PERF_SETTLE=${PERF_SETTLE:-3}
PERF_DUMPSYS=${PERF_DUMPSYS:-1}

mem_snap() {
	while read -r ms_k ms_v ms_rest; do
		emit meminfo phase="$1" key="$(sp "${ms_k%:}")" kb="$(sp "$ms_v")"
	done < "$R/proc/meminfo"
	z=$R/sys/block/zram0
	for a in disksize orig_data_size compr_data_size mem_used_total mem_used_max mem_limit zero_pages \
		num_reads num_writes failed_reads failed_writes invalid_io notify_free max_comp_streams \
		comp_algorithm mm_stat io_stat; do
		[ -r "$z/$a" ] && emit zram phase="$1" key="$a" value="$(sp "$(rd "$z/$a")")"
	done
	if [ -r "$R/proc/swaps" ]; then
		tail -n +2 "$R/proc/swaps" | while read -r sw_f sw_t sw_size sw_used sw_rest; do
			emit swap phase="$1" dev="$(sp "${sw_f##*/}")" size_kb="$sw_size" used_kb="$sw_used"
		done
	fi
	grep -E '^(pswpin|pswpout|pgmajfault|pgfault|allocstall|pgscan_|pgsteal_|kswapd_|pageoutrun|compact_stall|compact_fail|compact_success|workingset_|nr_free_pages|nr_file_pages|nr_anon_pages|nr_dirty|nr_writeback) ' \
		"$R/proc/vmstat" 2>/dev/null | while read -r vs_k vs_v; do
		emit vmstat phase="$1" key="$(sp "$vs_k")" value="$vs_v"
	done
	l=$R/sys/module/lowmemorykiller/parameters
	emit lmk phase="$1" minfree="$(sp "$(rd "$l/minfree")")" adj="$(sp "$(rd "$l/adj")")"
	k=$R/sys/kernel/mm/ksm
	[ -r "$k/run" ] && emit ksm phase="$1" run="$(rd "$k/run")" pages_shared="$(sp "$(rd "$k/pages_shared")")" \
		pages_sharing="$(sp "$(rd "$k/pages_sharing")")"
	emit mempids phase="$1" lmkd="$(pidof lmkd >/dev/null 2>&1 && echo 1 || echo 0)"
	if [ "$PERF_DUMPSYS" = 1 ]; then
		dumpsys meminfo -c 2>/dev/null </dev/null > "$PERF_TMP/meminfo-c"
		grep -E '^(ram|lostram|zram|tuning|oom),' "$PERF_TMP/meminfo-c" | while IFS= read -r dm_l; do
			emit dmem phase="$1" line="$(sp "$dm_l")"
		done
		grep '^proc,' "$PERF_TMP/meminfo-c" | cut -d, -f2 | sort | uniq -c | while read -r pc_n pc_c; do
			emit proccount phase="$1" category="$(sp "$pc_c")" n="$pc_n"
		done
		rm -f "$PERF_TMP/meminfo-c"
	fi
}

# The few values worth following round by round.
mem_mini() {
	mm=
	while read -r mm_k mm_v mm_rest; do
		case $mm_k in MemFree: | Cached: | SwapFree: | AnonPages:) mm="$mm ${mm_k%:}=$mm_v" ;; esac
	done < "$R/proc/meminfo"
	# shellcheck disable=SC2086
	emit memround round="$1" t="$(up)" $mm compr="$(sp "$(rd "$R/sys/block/zram0/compr_data_size")")"
}

# Kills after uptime $1: the kernel's low memory killer (both message formats of 3.4 trees),
# lmkd in user space, and ActivityManager's own (am_kill: the cached process limit and others).
kills_since() {
	k0=$(int "$1")
	dmesg 2>/dev/null </dev/null | grep -E "Killing '|send sigkill to " | while IFS= read -r kl; do
		kt=${kl#\[}; kt=${kt%%\]*}
		# shellcheck disable=SC2086
		set -- $kt
		kt=$1
		[ "$(int "$kt")" -ge "$k0" ] 2>/dev/null || continue
		kn= ka= kb=
		case $kl in
		*"Killing '"*)
			kn=${kl#*Killing \'}; kn=${kn%%\'*}
			ka=${kl#*adj }; ka=${ka%%,*}
			case $kl in *"to free "*kB*) kb=${kl#*to free }; kb=${kb%%kB*} ;; esac
			;;
		*)
			kr=${kl#*send sigkill to }
			kn=${kr#*\(}; kn=${kn%%\)*}
			ka=${kr#*adj }; ka=${ka%%,*}
			case $kr in *"size "*) kb=${kr#*size }; kb=${kb%%[!0-9]*}; [ -n "$kb" ] && kb=$((kb * 4)) ;; esac
			;;
		esac
		emit kill t="$kt" src=kernel name="$(pkgname "$kn")" adj="$(sp "$ka")" kb="$(sp "$kb")"
	done
	logcat -d -b main -v monotonic 2>/dev/null </dev/null | grep "lowmemorykiller: Kill '" | while IFS= read -r kl; do
		# shellcheck disable=SC2086
		set -- $kl
		kt=$1
		[ "$(int "$kt")" -ge "$k0" ] 2>/dev/null || continue
		kn=${kl#*Kill \'}; kn=${kn%%\'*}
		ka=${kl#*oom_score_adj }; ka=${ka%% *}
		kb=${kl#*to free }; kb=${kb%%kB*}
		emit kill t="$kt" src=lmkd name="$(pkgname "$kn")" adj="$(sp "$ka")" kb="$(sp "$kb")"
	done
	logcat -d -b events -v monotonic 2>/dev/null </dev/null | grep ' am_kill: ' | while IFS= read -r kl; do
		# shellcheck disable=SC2086
		set -- $kl
		kt=$1
		[ "$(int "$kt")" -ge "$k0" ] 2>/dev/null || continue
		# [user,pid,process,adj,reason]; only the first word of the reason is kept (the rest can
		# name another app).
		kv=${kl#*am_kill: \[}; kv=${kv%\]*}
		k_ifs=$IFS
		IFS=,
		# shellcheck disable=SC2086
		set -- $kv
		IFS=$k_ifs
		k_name=$3 k_adj=$4 k_reason=$5
		# shellcheck disable=SC2086
		set -- $k_reason
		emit kill t="$kt" src=am name="$(pkgname "$k_name")" adj="$(sp "$k_adj")" reason="$(sp "${1:-none}")"
	done
}

perf_env memory
t0=$(up)
emit memory start="$t0" mode="$(sp "$PERF_MEM_MODE")"
mem_snap start
if [ "$PERF_MEM_MODE" = switch ]; then
	screen_ready
	list=
	for app in $PERF_APPS; do
		comp=$(component "$app")
		if [ -n "$comp" ]; then list="$list $comp"; else emit switch app="$(pkgname "$app")" status=missing; fi
	done
	r=1
	while [ "$r" -le "$PERF_ROUNDS" ]; do
		for comp in $list; do
			t=$(up)
			start_wait "$comp"
			emit switch round="$r" t="$t" app="$(pkgname "${comp%%/*}")" state="$L_STATE" total_ms="$L_TOTAL" \
				status="$L_STATUS"
			home
			nap "$PERF_SETTLE"
		done
		mem_mini "$r"
		r=$((r + 1))
	done
fi
mem_snap end
kills_since "$t0"
emit memory end="$(up)"
