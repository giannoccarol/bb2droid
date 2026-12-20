#!/vendor/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
#
# BlackBerry Classic (Q20): action assignment for the six special keys (call, BlackBerry, end, back,
# trackpad click, middle side key), and the trackpad's mode.
# Installed as /vendor/bin/q20-keys.sh (root; called by the q20-keys-apply, q20-trackpad-apply and
# q20-keys services of init.classic.rc; domain q20_keys, sepolicy/vendor/q20_keys.te)
#
# The user's choice: properties persist.q20.key.<call|bb|end|back|click|mute>. Values (a value
# outside this list makes that key fall back to its default, with a log line):
#   dial            open the dialer. When no activity takes ACTION_DIAL, open the contacts
#   close           close the app task shown in front and go home
#   keycode:<N>     inject Android key code N (1 to 4 digits)
#   app:<package>   open the launcher activity of that app (package names of [A-Za-z0-9._] only)
#   ringer          cycle the ringer mode: sound → vibrate → silent → sound (without a vibrator
#                   motor, sound ↔ silent). Announced by the volume panel and a toast
#   recents home back menu click notifications assist callkey contacts search mute playpause none
#                   actions the kernel produces itself. They leave as keys of the PM8922_keypad
#                   device and PM8922_keypad.kl turns them into Android keys
#                   (mute = the media mute key VOLUME_MUTE, playpause = play/pause)
# Defaults (property unset): call=dial bb=recents end=close back=back click=click mute=ringer
# On-screen choice: the key-settings app in the launcher (/vendor/app/Q20Keys). From a shell:
# setprop persist.q20.key.<key> <value> (an empty value = the default).
#
# The trackpad (kernel patch 0196, upstream 0151): properties persist.q20.trackpad.<name>. A value outside the
# list makes that setting fall back to its default, with a log line; so does an empty value.
#   mode        keys (default): the trackpad moves between items, as arrow keys
#               pointer: the trackpad moves an arrow on the screen, the click taps where it points
#               and Alt + click is the secondary button
#   threshold   4 to 255, default 26: counts of motion for one arrow key in keys mode (less = more
#               sensitive)
#   flick       0 (default, off) or 2 to 10: that many quick steps up or down send Page Up or Page
#               Down once, in keys mode
#   guard_ms    0 (off) to 1000, default 150: how long after the trackpad sent something a touch
#               that starts at the bottom edge of the screen is ignored
# On-screen choice of mode and threshold: the same key-settings app. From a shell:
# setprop persist.q20.trackpad.mode pointer
#
# Actions of this script
#   trackpad  read the four trackpad properties and write them to mode, threshold, flick and
#           guard_ms of /sys/devices/platform/q20-trackpad (the kernel's words for the mode are
#           keys and mouse). A file that is not there is skipped; without the file mode (older
#           kernel, or the trackpad did not start) it does nothing and exits.
#   apply   read the six properties and write them to /sys/devices/platform/q20-keypad/special as
#           one line ("call=hot bb=recents …"). Actions the kernel does not know (dial, close,
#           ringer, keycode:N, app:<package>) are written as hot; such a key is then reported on the
#           q20-hotkeys device only. Without the sysfs file (older kernel) it does nothing and exits.
#   daemon  on every press (value 1) on the q20-hotkeys device, act according to the property value
#           at that moment. Exits at once when the device is absent (older kernel). A daemon that
#           is already running is taken down first.
#   stop    take down the running daemon (shell, reader, the subshell behind the pipe). init's
#           `stop q20-keys` did not do it when this was written: the 12L init finds and kills a
#           service through cgroup.procs of cgroup v2 (system/core/libprocessgroup/processgroup.cpp
#           KillProcessGroup, DoKillProcessGroupOnce); the 3.4 kernel of this phone has no
#           cgroup v2, the file could not be opened, and a file that cannot be opened counts as
#           "already dead" with no signal sent. init.classic.rc now mounts a cgroup v1 hierarchy
#           at that path ("on early-init", "Process groups"), with which `stop` ended a service
#           on a phone (another service, not this one). This action does not depend on it and
#           stays: it kills by the recorded pid.
#           To stop: /vendor/bin/q20-keys.sh stop    To start again: start q20-keys (after stop)
#
# A property value is used only after it has passed the allow list and character checks of valid()
# below, and even then it is passed on as a single command argument only (no eval, no sh -c).
# `cmd` is called instead of `am` and `input`: in 12L both are shell scripts that call
# `cmd activity` and `cmd input`, which only starts one more shell. `cmd` is a small binder client
# that does not start app_process.
# The comment above each function names the LineageOS 19.1 source that defines the command format.

# /vendor/bin/sh (mksh) replaces PATH with /vendor/bin:/vendor/xbin whatever the environment says
# (external/mksh/Android.bp MKSH_DEFPATH_OVERRIDE, src/main.c). cmd exists only in /system/bin, so
# PATH is set again here (without it: "cmd: inaccessible or not found", rc=127). cmd is also called
# by absolute path.
PATH=${Q20_KEYS_PATH:-/system/bin:/system/xbin:/vendor/bin:/vendor/xbin}
export PATH
CMD=/system/bin/cmd
[ -x "$CMD" ] || CMD=cmd

KEYS="call bb end back click mute"
# Overrides for testing (exercising the branches on a host with a fake sysfs and a fake reader).
# init does not set these variables.
SPECIAL=${Q20_KEYS_SPECIAL:-/sys/devices/platform/q20-keypad/special}
TRACKPAD=${Q20_KEYS_TRACKPAD:-/sys/devices/platform/q20-trackpad}
READER=${Q20_KEYS_READER:-/vendor/bin/q20-evread}
SYSNAMES=${Q20_KEYS_SYSNAMES:-/sys/class/input}
PIDFILE=${Q20_KEYS_PIDFILE:-/dev/q20-keys.pid}
HOTDEV=q20-hotkeys

say() {
	log -t q20-keys "$*"
}

# $1 = key name → DEF
key_default() {
	case $1 in
	call) DEF=dial ;;
	bb) DEF=recents ;;
	end) DEF=close ;;
	back) DEF=back ;;
	click) DEF=click ;;
	mute) DEF=ringer ;;
	*) DEF=none ;;
	esac
}

# $1 = property value. Returns 0 when allowed.
valid() {
	case $1 in
	dial | close | ringer | recents | home | back | menu | click | notifications | assist | callkey | contacts | search | mute | playpause | none)
		return 0
		;;
	keycode:*)
		v_n=${1#keycode:}
		case $v_n in
		'' | *[!0-9]*) return 1 ;;
		esac
		[ ${#v_n} -le 4 ]
		return
		;;
	app:*)
		v_p=${1#app:}
		case $v_p in
		'' | *[!A-Za-z0-9._]*) return 1 ;;
		esac
		[ ${#v_p} -le 128 ]
		return
		;;
	esac
	return 1
}

# $1 = key name → ACT (the validated action)
resolve() {
	key_default "$1"
	r_raw=$(getprop "persist.q20.key.$1")
	if [ -z "$r_raw" ]; then
		ACT=$DEF
	elif valid "$r_raw"; then
		ACT=$r_raw
	else
		say "persist.q20.key.$1: value not allowed, using default $DEF"
		ACT=$DEF
	fi
}

# ---------------------------------------------------------------------------------------------------
# apply
# ---------------------------------------------------------------------------------------------------
# When the six properties change in quick succession, init's `start q20-keys-apply` calls overlap (a
# start of a oneshot that is already running is ignored). So after writing, the properties are read
# again and, if a value changed meanwhile, written once more (at most five times).
build_line() {
	LINE=
	for b_k in $KEYS; do
		resolve "$b_k"
		case $ACT in
		dial | close | ringer | keycode:* | app:*) b_a=hot ;;
		*) b_a=$ACT ;;
		esac
		LINE="$LINE$b_k=$b_a "
	done
	LINE=${LINE% }
}

do_apply() {
	[ -e "$SPECIAL" ] || exit 0
	a_prev=
	a_n=0
	while [ "$a_n" -lt 5 ]; do
		build_line
		[ "$LINE" = "$a_prev" ] && break
		if echo "$LINE" > "$SPECIAL"; then
			say "special <- $LINE"
		else
			say "special: write failed for: $LINE"
			exit 1
		fi
		a_prev=$LINE
		a_n=$((a_n + 1))
	done
	exit 0
}

# ---------------------------------------------------------------------------------------------------
# trackpad
# ---------------------------------------------------------------------------------------------------
# $1 = property name after persist.q20.trackpad., $2 = lowest, $3 = highest, $4 = default → NUM.
# Digits only, at most four, no leading zero (a shell would read one as octal).
tp_number() {
	NUM=$4
	tn_raw=$(getprop "persist.q20.trackpad.$1")
	[ -z "$tn_raw" ] && return 0
	case $tn_raw in
	*[!0-9]* | 0?* | ?????*) ;;
	*)
		if [ "$tn_raw" -ge "$2" ] && [ "$tn_raw" -le "$3" ]; then
			NUM=$tn_raw
			return 0
		fi
		;;
	esac
	say "persist.q20.trackpad.$1: value not allowed, using default $4"
}

# → TP_MODE (the kernel's word), TP_THR, TP_FLICK, TP_GUARD
tp_values() {
	tv_mode=$(getprop persist.q20.trackpad.mode)
	case $tv_mode in
	'' | keys) TP_MODE=keys ;;
	pointer) TP_MODE=mouse ;;
	*)
		say "persist.q20.trackpad.mode: value not allowed, using default keys"
		TP_MODE=keys
		;;
	esac
	tp_number threshold 4 255 26
	TP_THR=$NUM
	tp_number flick 0 10 0
	TP_FLICK=$NUM
	if [ "$TP_FLICK" = 1 ]; then
		say "persist.q20.trackpad.flick: value not allowed, using default 0"
		TP_FLICK=0
	fi
	tp_number guard_ms 0 1000 150
	TP_GUARD=$NUM
}

# $1 = file name, $2 = value
tp_write() {
	[ -e "$TRACKPAD/$1" ] || return 0
	if echo "$2" > "$TRACKPAD/$1"; then
		say "trackpad $1 <- $2"
	else
		say "trackpad $1: write failed for: $2"
		TP_FAILED=1
	fi
}

# As apply: the properties are read again after writing, for a start that init ignored because
# this action was still running.
do_trackpad() {
	[ -e "$TRACKPAD/mode" ] || exit 0
	TP_FAILED=0
	t_prev=
	t_n=0
	while [ "$t_n" -lt 5 ]; do
		tp_values
		t_now="$TP_MODE $TP_THR $TP_FLICK $TP_GUARD"
		[ "$t_now" = "$t_prev" ] && break
		tp_write threshold "$TP_THR"
		tp_write flick "$TP_FLICK"
		tp_write guard_ms "$TP_GUARD"
		tp_write mode "$TP_MODE"
		t_prev=$t_now
		t_n=$((t_n + 1))
	done
	exit "$TP_FAILED"
}

# ---------------------------------------------------------------------------------------------------
# daemon
# ---------------------------------------------------------------------------------------------------
# cmd input keyevent <N>: InputShellCommand.runKeyEvent → KeyEvent.keyCodeFromString (which also
# takes a numeric string); injects a press/release pair
# (frameworks/base/services/core/java/com/android/server/input/InputShellCommand.java).
# The functions below leave what they did as one line in RES, and the daemon writes that line to
# logcat (q20-keys) for every press.
# The standard input of cmd is redirected to /dev/null: these functions run inside the while loop
# that reads the reader's pipe, and cmd hands its own standard input on to system_server. With the
# pipe attached there would be no telling who reads the next event line.
first_line() {
	FL=${1%%
*}
}

key() {
	k_out=$("$CMD" input keyevent "$1" < /dev/null 2>&1)
	k_rc=$?
	if [ "$k_rc" = 0 ] && [ -z "$k_out" ]; then
		RES="keyevent $1 ok"
		return 0
	fi
	first_line "$k_out"
	RES="keyevent $1 FAILED rc=$k_rc: $FL"
	return 1
}

# Uptime in whole seconds → NOW. 0 when /proc/uptime cannot be read.
now() {
	NOW=0
	[ -r /proc/uptime ] && IFS=' .' read -r NOW n_rest < /proc/uptime
	case $NOW in
	'' | *[!0-9]*) NOW=0 ;;
	esac
}

# cmd package resolve-activity --brief <intent>: two lines when found ("priority=…" and
# "package/.Class"), "No activity found" otherwise (PackageManagerShellCommand.java
# runResolveActivity, printResolveInfo).
# With several candidates and no default, android/com.android.internal.app.ResolverActivity comes back.
# When the last line has the form "package/class" it is put in COMP and 0 is returned; otherwise
# COMP is emptied and 1 returned.
resolve_comp() {
	COMP=
	rc_out=$("$CMD" package resolve-activity --brief "$@" < /dev/null 2>&1)
	rc_last=${rc_out##*
}
	case $rc_last in
	*[!A-Za-z0-9._/\$]* | '' | /* | */) return 1 ;;
	*/*) COMP=$rc_last ;;
	*) return 1 ;;
	esac
	return 0
}

# cmd activity start-activity <intent>: "Starting: Intent { … }" on success, "Error: …" on standard
# error on failure (ActivityManagerShellCommand.java runStartActivity). -W is not given, so it does
# not wait for the activity to come up.
# The command adds FLAG_ACTIVITY_NEW_TASK itself.
# Success only when "Starting:" is present and neither "Error" nor "Exception" is. The first line of
# the output is left in SA_MSG.
start_activity() {
	sa_out=$("$CMD" activity start-activity "$@" < /dev/null 2>&1)
	first_line "$sa_out"
	SA_MSG=$FL
	case $sa_out in
	*Error* | *Exception*) return 1 ;;
	*Starting:*) return 0 ;;
	esac
	return 1
}

# dial: open the activity that takes ACTION_DIAL when there is one, the contacts otherwise (an image
# built with Q20_WITH_DIALER=false has no dialer).
# The result of the check is remembered: "present" until a start fails, "absent" for 300 seconds
# (during which a press costs a single command).
# NonPhoneActivity of the contacts app does not count as a dialer: on a phone without telephony it
# takes tel: intents and exits at once when there is no number
# (packages/apps/Contacts/AndroidManifest.xml, NonPhoneActivity.java).
# The contacts are opened with MAIN + CATEGORY_APP_CONTACTS (the PeopleActivity filter of the same
# manifest).
DIAL_STATE=
DIAL_AT=0
do_dial() {
	now
	if [ "$DIAL_STATE" = no ] && [ $((NOW - DIAL_AT)) -ge 300 ]; then
		DIAL_STATE=
	fi
	if [ -z "$DIAL_STATE" ]; then
		DIAL_COMP=
		if resolve_comp -a android.intent.action.DIAL; then
			DIAL_COMP=$COMP
		fi
		case $DIAL_COMP in
		'' | *NonPhoneActivity) DIAL_COMP= ;;
		esac
		if [ -n "$DIAL_COMP" ]; then
			DIAL_STATE=yes
		else
			DIAL_STATE=no
			DIAL_AT=$NOW
		fi
	fi
	if [ "$DIAL_STATE" = yes ]; then
		if start_activity -a android.intent.action.DIAL; then
			RES="dialer $DIAL_COMP started"
			return 0
		fi
		DIAL_STATE=
		say "dial: start of $DIAL_COMP FAILED ($SA_MSG), opening contacts instead"
	fi
	if start_activity -a android.intent.action.MAIN -c android.intent.category.APP_CONTACTS; then
		RES="no dialer, contacts started"
		return 0
	fi
	RES="no dialer, contacts FAILED: $SA_MSG"
	return 1
}

# app:<package>: open with the intent the launcher uses when its icon is tapped (MAIN + LAUNCHER +
# component, NEW_TASK|RESET_TASK_IF_NEEDED = 0x10200000). If the app is already running, its task
# comes to the front. The component is looked up once and remembered (a list of
# "package=component " entries).
APPCACHE=
do_app() {
	da_pkg=$1
	da_comp=
	case " $APPCACHE" in
	*" $da_pkg="*)
		da_rest=" $APPCACHE"
		da_rest=${da_rest#*" $da_pkg="}
		da_comp=${da_rest%% *}
		;;
	esac
	if [ -z "$da_comp" ]; then
		if resolve_comp -a android.intent.action.MAIN -c android.intent.category.LAUNCHER -p "$da_pkg"; then
			case $COMP in
			"$da_pkg"/*)
				da_comp=$COMP
				APPCACHE="$APPCACHE$da_pkg=$da_comp "
				;;
			esac
		else
			first_line "$rc_out"
			RES="$da_pkg has no launcher activity (not installed?): $FL"
			return 1
		fi
	fi
	if [ -n "$da_comp" ]; then
		if start_activity -n "$da_comp" -a android.intent.action.MAIN -c android.intent.category.LAUNCHER -f 0x10200000; then
			RES="$da_comp started"
			return 0
		fi
		APPCACHE=
		RES="$da_comp FAILED: $SA_MSG"
		return 1
	fi
	# Several launcher activities, so the chooser (ResolverActivity) came back: name only the
	# package and let the system choose.
	if start_activity -a android.intent.action.MAIN -c android.intent.category.LAUNCHER -p "$da_pkg"; then
		RES="$da_pkg started through the chooser"
		return 0
	fi
	RES="$da_pkg FAILED: $SA_MSG"
	return 1
}

# close: close the app task shown in front and go home.
# cmd activity stack info 1 1 = the topmost root task that is full screen
# (WINDOWING_MODE_FULLSCREEN 1) and an ordinary app (ACTIVITY_TYPE_STANDARD 1)
# (ActivityManagerShellCommand.java runStack → runRootTaskInfo, TaskDisplayArea.getRootTask: the
# home and recents screens have another type and do not show up here). The output is
# ActivityTaskManager.RootTaskInfo.toString (ActivityTaskManager.java):
#   RootTask id=<N> bounds=[…] displayId=0 userId=0
#    configuration=…
#     taskId=<N>: <component> bounds=[…] userId=0 visible=<true|false> topActivity=ComponentInfo{<package>/<class>}
# When there is no such task the output is the single line "null". visible says whether that root
# task should be visible now (RootWindowContainer.java).
# The task is closed when: the id parsed as a number, it is visible, and the package of the top
# activity is not home, SystemUI or a setup wizard.
# Otherwise only the home key is pressed. Closing is cmd activity stack remove <id>
# (runRootTaskRemove → ActivityTaskManagerService.removeTask: it also leaves the recents list).
# The order is home key first, close second: closing first would bring the app underneath to the
# front for a moment before home takes over.
# The home key is sent even when a step fails. Whether the task was closed, and why not, ends up in
# the log through RES.
HOMEPKG=
do_close() {
	dc_out=$("$CMD" activity stack info 1 1 < /dev/null 2>&1)
	dc_id=
	dc_pkg=
	dc_vis=0
	case $dc_out in
	"RootTask id="*)
		dc_t=${dc_out#RootTask id=}
		dc_id=${dc_t%%[!0-9]*}
		;;
	esac
	case $dc_out in
	*" visible=true"*) dc_vis=1 ;;
	esac
	case $dc_out in
	*" topActivity=ComponentInfo{"*)
		dc_t=${dc_out#*" topActivity=ComponentInfo{"}
		dc_pkg=${dc_t%%/*}
		;;
	esac
	case $dc_pkg in
	*[!A-Za-z0-9._]*) dc_pkg= ;;
	esac

	key 3
	dc_home=$RES

	if [ -z "$dc_id" ] || [ ${#dc_id} -gt 9 ]; then
		first_line "$dc_out"
		RES="home only ($dc_home): no app task to close, stack info said: $FL"
		return 0
	fi
	if [ "$dc_vis" != 1 ] || [ -z "$dc_pkg" ]; then
		RES="home only ($dc_home): top app task $dc_id is not on screen"
		return 0
	fi
	case $dc_pkg in
	com.android.systemui | org.lineageos.setupwizard | com.google.android.setupwizard | com.android.provision)
		RES="home only ($dc_home): task $dc_id belongs to $dc_pkg, never closed"
		return 0
		;;
	esac
	if [ -z "$HOMEPKG" ]; then
		if resolve_comp -a android.intent.action.MAIN -c android.intent.category.HOME; then
			HOMEPKG=${COMP%%/*}
		fi
	fi
	if [ -z "$HOMEPKG" ] || [ "$dc_pkg" = "$HOMEPKG" ]; then
		RES="home only ($dc_home): task $dc_id is the home app $dc_pkg, or the home app is unknown (${HOMEPKG:-?})"
		return 0
	fi
	dc_rm=$("$CMD" activity stack remove "$dc_id" < /dev/null 2>&1)
	dc_rc=$?
	if [ "$dc_rc" = 0 ] && [ -z "$dc_rm" ]; then
		RES="home ($dc_home), closed task $dc_id of $dc_pkg"
		return 0
	fi
	first_line "$dc_rm"
	RES="home ($dc_home), remove of task $dc_id of $dc_pkg FAILED rc=$dc_rc: $FL"
	return 1
}

# ringer: cycle the ringer mode. 12L has no shell command that changes the ringer mode (`cmd audio`
# starts with Android 13, and `cmd media_session volume` handles stream volume only:
# frameworks/base/services/core/java/com/android/server/media/VolumeCtrl.java).
# So a broadcast is sent to RingerReceiver of /vendor/app/Q20Keys. It changes the mode with
# AudioManager.setRingerModeInternal, shows the volume panel and a toast, and returns the result
# code 10 + the new mode (10 silent, 11 vibrate, 12 sound).
# cmd activity broadcast prints "Broadcast completed: result=<N>" when done
# (ActivityManagerShellCommand.java runSendBroadcast, IntentReceiver.performReceive).
# 0x10000020 = RECEIVER_FOREGROUND | INCLUDE_STOPPED_PACKAGES.
# When the app is missing or the answer differs, the media mute key (164) is sent instead and RES
# says so.
do_ringer() {
	dr_out=$("$CMD" activity broadcast -n org.q20.keys/.RingerReceiver -a org.q20.keys.action.CYCLE_RINGER -f 0x10000020 < /dev/null 2>&1)
	case $dr_out in
	*"result=10"*) RES="ringer -> silent" ;;
	*"result=11"*) RES="ringer -> vibrate" ;;
	*"result=12"*) RES="ringer -> sound" ;;
	*)
		dr_last=${dr_out##*
}
		key 164
		RES="ringer FAILED ($dr_last), sent media mute instead: $RES"
		return 1
		;;
	esac
	return 0
}

# $1 = the validated action. An action the kernel produces itself can arrive here too (the kernel
# defaults call=hot and end=hot before apply has run, or right after a property changed). The
# Android key code with the same meaning is injected then.
act() {
	RES=
	case $1 in
	none) RES="nothing to do" ;;
	dial) do_dial ;;
	close) do_close ;;
	ringer) do_ringer ;;
	keycode:*) key "${1#keycode:}" ;;
	app:*) do_app "${1#app:}" ;;
	back) key 4 ;;
	home) key 3 ;;
	menu) key 82 ;;
	recents) key 187 ;;
	click) key 23 ;;
	notifications) key 83 ;;
	assist) key 219 ;;
	callkey) key 5 ;;
	contacts) key 207 ;;
	search) key 84 ;;
	mute) key 164 ;;
	playpause) key 85 ;;
	esac
}

have_hotdev() {
	for h_f in "$SYSNAMES"/event*/device/name; do
		[ -r "$h_f" ] || continue
		h_n=
		read -r h_n < "$h_f"
		[ "$h_n" = "$HOTDEV" ] && return 0
	done
	return 1
}

# $1 = pid. Returns 0 when that process is a daemon of this script.
is_daemon() {
	case $1 in
	'' | *[!0-9]* | 0 | 1) return 1 ;;
	esac
	[ -r "/proc/$1/cmdline" ] || return 1
	id_c=$(tr '\000' ' ' < "/proc/$1/cmdline" 2> /dev/null)
	case $id_c in
	*q20-keys.sh*daemon*) return 0 ;;
	esac
	return 1
}

# Take down the recorded daemon. init starts a service as the leader of its own process group
# (system/core/init/service_utils.cpp, setpgid(0, getpid())), so killing the group also kills the
# reader and the subshell. When it is not a group leader (started by hand) only the shell is killed:
# the reader dies with its parent (PR_SET_PDEATHSIG) and the subshell ends when the pipe closes.
# $1 = a pid not to kill (the caller itself). Returns 0 when something was taken down.
stop_old() {
	so_pid=
	[ -r "$PIDFILE" ] && read -r so_pid < "$PIDFILE"
	[ "$so_pid" = "$1" ] && return 1
	is_daemon "$so_pid" || return 1
	so_pg=
	[ -r "/proc/$so_pid/stat" ] && so_pg=$(cut -d ' ' -f 5 < "/proc/$so_pid/stat" 2> /dev/null)
	if [ "$so_pg" = "$so_pid" ]; then
		kill -9 -- "-$so_pid" 2> /dev/null
	else
		kill -9 "$so_pid" 2> /dev/null
	fi
	say "stopped daemon $so_pid"
	return 0
}

do_stop() {
	if stop_old ""; then
		rm -f "$PIDFILE"
		exit 0
	fi
	say "stop: no daemon running"
	exit 0
}

do_daemon() {
	stop_old "$$"
	echo "$$" > "$PIDFILE"
	if ! have_hotdev; then
		say "no $HOTDEV input device (older kernel), nothing to do"
		exit 0
	fi
	say "listening on $HOTDEV (reader $READER)"
	d_n=0
	while [ "$d_n" -lt 5 ]; do
		# The reader prints one line "<Linux code> <value>" per key event. Only presses (1) count.
		"$READER" "$HOTDEV" | while read -r d_code d_value d_rest; do
			[ "$d_value" = 1 ] || continue
			case $d_code in
			185) d_key=call ;;
			186) d_key=bb ;;
			187) d_key=end ;;
			188) d_key=back ;;
			189) d_key=click ;;
			190) d_key=mute ;;
			*)
				say "press of unknown code $d_code ignored"
				continue
				;;
			esac
			resolve "$d_key"
			# Two lines per press: what was received (before acting, without waiting) and what was
			# done (after acting).
			say "press $d_key (code $d_code) -> $ACT" &
			act "$ACT"
			say "done  $d_key -> $ACT: $RES"
		done
		d_n=$((d_n + 1))
		say "reader ended, retry $d_n/5"
		sleep 2
		have_hotdev || break
	done
	say "giving up"
	exit 1
}

case "$1" in
apply) do_apply ;;
trackpad) do_trackpad ;;
daemon) do_daemon ;;
stop) do_stop ;;
*)
	echo "usage: q20-keys.sh apply|trackpad|daemon|stop" >&2
	exit 64
	;;
esac
