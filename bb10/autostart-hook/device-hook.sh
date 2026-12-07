# SPDX-License-Identifier: Apache-2.0
# Copyright The bb2droid Authors
# shellcheck shell=ksh
#
# Places and removes the autostart hook on the phone. It is not run by itself: the installer (installer/bb2droid)
# sends installer/phone/common.sh followed by this file to a BB10 root shell, and common.sh describes the record
# lines it answers in and the manifest it writes to.
#	sh -s hook-probe | hook-note | hook-place <sha256> | hook-remove
#
# The hook is one added file, libslog2.so.1 in the native/lib folder of the stock app sys.smartcardnfcdriver (see
# README.md). The folder belongs to a stock app and may hold a hook somebody else placed, so the rules are narrow:
#   - A file that is already there is never replaced, upgraded or removed, whatever it is. hook-note records it in
#     the manifest as `external` and that is all.
#   - hook-place adds the file only where there is none, with the owner and group of the stock app's own folder, and
#     records it (state=placed, its SHA-256, and whether the lib folder had to be created).
#   - hook-remove deletes the file only when the manifest says this installer placed it and its SHA-256 is still the
#     recorded one. A lib folder is removed only when the installer created it and it is empty.
#   - The hook's start count, /var/rootdata/bb2droid-autostart-hook.count (README.md, "Boot-loop failsafe"), belongs to
#     the hook this installer placed: hook-place deletes one left by an earlier hook (it would start the new one switched
#     off), hook-remove deletes it with the hook. Next to a hook that is not ours it is never touched.
# There must be exactly one folder /apps/sys.smartcardnfcdriver.*; with none or several nothing is touched.
#
#	hook-probe    hook result=ok found=noapp|absent|file record=<manifest state>|none same=0|1|unknown
#	              (same: does the file have the SHA-256 the manifest records)
#	hook-note     record an existing file as external, or the absence of a hook as none
#	hook-place    the file was uploaded to /var/addons/bb2droid/stage/libslog2.so.1 and has that SHA-256
#	hook-remove   hook result=ok action=removed|left why=<reason>

main() {
STEP=${1:-}
[ $# -gt 0 ] && shift
need_root
hk_name=libslog2.so.1
hk_app=; hk_n=0
for hk_d in /apps/sys.smartcardnfcdriver.*; do
	if [ -d "$hk_d" ]; then hk_app=$hk_d; hk_n=$((hk_n + 1)); fi
done
hk_lib=$hk_app/native/lib
hk_t=$hk_lib/$hk_name
hk_r=; [ -f "$MAN" ] && hk_r=$(man_rec hook)
hk_count=$RD/bb2droid-autostart-hook.count
hk_rs=$(man_field "$hk_r" state); hk_rh=$(man_field "$hk_r" sha256); hk_rl=$(man_field "$hk_r" libdir)

case $STEP in
hook-probe)
	STEP=hook
	[ $hk_n = 1 ] || { rec "hook result=ok found=noapp record=${hk_rs:-none} same=unknown"; exit 0; }
	if [ -e "$hk_t" ]; then
		hk_same=unknown
		if tool_ok && is_hex64 "$hk_rh"; then
			if [ "$(sha_of "$hk_t")" = "$hk_rh" ]; then hk_same=1; else hk_same=0; fi
		fi
		rec "hook result=ok found=file record=${hk_rs:-none} same=$hk_same"
	else
		rec "hook result=ok found=absent record=${hk_rs:-none} same=unknown"
	fi
	;;
hook-note)
	STEP=hook
	[ -f "$MAN" ] || fail no-manifest
	if [ $hk_n = 1 ] && [ -e "$hk_t" ]; then
		case $hk_rs in placing | placed) rec "hook result=ok action=none"; exit 0 ;; esac
		hk_h=-
		tool_ok && hk_h=$(sha_of "$hk_t")
		is_hex64 "$hk_h" || hk_h=-
		man_drop hook
		man_put hook "$hk_t" state=external "sha256=$hk_h" libdir=na
		rec "hook result=ok action=noted-external"
	else
		man_drop hook
		man_put hook - state=none sha256=- libdir=na
		rec "hook result=ok action=noted-none"
	fi
	;;
hook-place)
	STEP=hook
	is_hex64 "${1:-}" || fail usage
	[ -f "$MAN" ] || fail no-manifest
	[ $hk_n = 1 ] || fail noapp
	tool_ok || fail no-tool
	[ "$(sha_of "$STG/$hk_name")" = "$1" ] || fail staged-differs
	if [ -e "$hk_t" ]; then
		# only a file this installer was placing when it was interrupted is taken as its own
		case $hk_rs in placing | placed) ;; *) fail exists ;; esac
		[ "$hk_rh" = "$1" ] && [ "$(sha_of "$hk_t")" = "$1" ] || fail exists
		hk_l=$hk_rl
	else
		[ -d "$hk_app/native" ] || fail no-native
		if [ "$hk_rs" = placing ] && [ "$hk_rl" = created ]; then hk_l=created
		elif [ -d "$hk_lib" ]; then hk_l=existing
		else hk_l=created; fi
	fi
	hk_own=$(ls -ldn "$hk_app" 2> /dev/null | awk 'NR == 1 { print $3 ":" $4 }')
	case $hk_own in "" | : | *[!0-9:]*) fail owner ;; esac
	man_drop hook
	man_put hook "$hk_t" state=placing "sha256=$1" "libdir=$hk_l"
	rm -f "$hk_count" "$hk_count.new"
	if [ ! -d "$hk_lib" ]; then
		mkdir "$hk_lib" || fail mkdir
		chown "$hk_own" "$hk_lib"; chmod 755 "$hk_lib"
	fi
	if [ ! -e "$hk_t" ]; then
		cp "$STG/$hk_name" "$hk_t" || fail copy
	fi
	chown "$hk_own" "$hk_t"; chmod 755 "$hk_t"
	[ "$(sha_of "$hk_t")" = "$1" ] || { rm -f "$hk_t"; fail copy; }
	man_put hook "$hk_t" state=placed "sha256=$1" "libdir=$hk_l"
	sync
	rec "hook result=ok action=placed"
	;;
hook-remove)
	STEP=hook
	[ -f "$MAN" ] || fail no-manifest
	case $hk_rs in
	placing | placed) ;;
	removed) rec "hook result=ok action=none"; exit 0 ;;
	external) rec "hook result=ok action=left why=external"; exit 0 ;;
	*) rec "hook result=ok action=left why=not-placed"; exit 0 ;;
	esac
	if [ $hk_n != 1 ] || [ "$(man_id "$hk_r")" != "$hk_t" ]; then rec "hook result=ok action=left why=moved"; exit 0; fi
	if [ -e "$hk_t" ]; then
		tool_ok || { rec "hook result=ok action=left why=unverifiable"; exit 0; }
		[ "$(sha_of "$hk_t")" = "$hk_rh" ] || { rec "hook result=ok action=left why=changed"; exit 0; }
		rm -f "$hk_t" || fail rm
		[ -e "$hk_t" ] && fail rm
	fi
	[ "$hk_rl" = created ] && rm_empty_dir "$hk_lib" 2> /dev/null
	rm -f /accounts/1000/shared/downloads/bb2droid-autostart-hook.log "$hk_count" "$hk_count.new"
	man_put hook "$hk_t" state=removed "sha256=$hk_rh" "libdir=$hk_rl"
	sync
	rec "hook result=ok action=removed"
	;;
*)
	fail usage
	;;
esac
exit 0
}

main "$@" < /dev/null
